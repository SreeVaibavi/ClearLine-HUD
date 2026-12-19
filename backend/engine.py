import time, threading, base64, traceback, json
import cv2
from . import config, db, fusion, messages
from .accident import AccidentDetector
from .alerts import AlertManager
from .camera import VideoSource
from .detector import Detector
from .driver_monitor import DriverMonitor
from .emergency import EmergencyManager
from .road_hazards import HeuristicHazards
from .road_memory import RoadMemory
from .sensors import Sensors
from .tracker import Tracker
from .v2x import V2XBus
from . import weather as weather_mod

VIEWS = ["front", "rear", "left", "right"]


def b64jpg(img, q):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return base64.b64encode(buf).decode() if ok else ""


class ViewState:
    def __init__(self, name):
        self.name, self.src, self.tracker, self.error = name, None, Tracker(), None
        self.heur = HeuristicHazards()
        self.last = None


class Engine:
    def __init__(self):
        self.cfg = config.get()
        self.views = {v: ViewState(v) for v in VIEWS}
        self.driver_src = None
        self.driver_error = None
        self.browser_frames = {}   # view -> (frame_bgr, ts, kind)
        self.browser_results = {}  # view -> dict (last processed objects/hazards/weather)
        self._frame_times = []     # recent real AI-processed frame timestamps (last 2s)
        self.sensors = Sensors()
        self.alerts = AlertManager()
        self.road_memory = RoadMemory()
        self.v2x = V2XBus()
        self.driver_monitor = DriverMonitor()
        self.accident = AccidentDetector()
        self.emergency = EmergencyManager()
        self.detector = None
        self.detector_status = "LOADING MODEL..."
        self.running = False
        self.seq = 0
        self.state_json = "{}"
        self.state = {}
        self.perf = {"fps": 0.0, "detect_ms": 0.0, "frame_ms": 0.0, "alert_latency_ms": None}
        self.injected_events = []  # list of (expiry_ts, event_dict)
        self.last_crash_note = None
        self.pending_spoken = []
        self.lock = threading.Lock()

    def ingest_browser_frame(self, view, jpeg_bytes):
        """Accept a live JPEG frame captured by the browser's real webcam (getUserMedia)."""
        import numpy as np
        if view not in self.views and view != "driver":
            return False, "Unknown view", None
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            return False, "Invalid JPEG frame", None
        now = time.time()
        with self.lock:
            self.browser_frames[view] = (frame, now, "LIVE WEBCAM")
        if view == "driver":
            drv = self.driver_monitor.analyze(frame)
            return True, "ok", {"driver": drv}
        res = self.process_single_frame(view, frame, now)
        with self.lock:
            self.browser_results[view] = res
        return True, "ok", res

    def process_single_frame(self, name, frame, t):
        """Run AI detection, tracking, weather, predictive fusion & road hazards on one frame."""
        cfg = self.cfg
        v = self.views[name]
        fw = cfg["frame_width"]
        if frame.shape[1] > fw:
            frame = cv2.resize(frame, (fw, int(frame.shape[0] * fw / frame.shape[1])))
        td = time.time()
        dets = self.detector.detect(frame, cfg["conf"]) if self.detector else []
        det_ms = round((time.time() - td) * 1000, 1)
        now_done = time.time()
        with self.lock:
            self._frame_times.append(now_done)
            self._frame_times = [x for x in self._frame_times if now_done - x <= 2.5]
        dets = v.tracker.update(dets, t)
        wx = weather_mod.analyze(frame)
        objs, evs = fusion.analyze_view(name, frame, dets, t, cfg, wx)
        hz = []
        if name == "front" and self.detector:
            hz = self.detector.detect_hazards(frame)
            if not hz and cfg.get("heuristic_hazards", True):
                hz = v.heur.detect(frame, [o["bbox"] for o in objs])
            evs += fusion.hazard_events(hz, cfg)
            gps = self.sensors.gps.read(allow_sim=bool(cfg.get("sim_sensors", True)))
            self.road_memory.record(hz, name, gps, cfg)
        return {
            "w": frame.shape[1],
            "h": frame.shape[0],
            "objects": objs,
            "hazards": hz,
            "weather": wx,
            "events": evs,
            "detect_ms": det_ms,
            "ts": time.time(),
        }

    def reload_detector(self):
        self.detector = Detector(config.get())
        self.detector_status = self.detector.status
        return self.detector_status

    def set_source(self, view, source):
        if view == "driver":
            with self.lock:
                if self.driver_src:
                    self.driver_src.release()
                self.driver_src, self.driver_error = None, None
                if str(source).strip() == "":
                    return True, "driver camera stopped"
                s = VideoSource(source, mirror=True)
                if not s.ok:
                    self.driver_error = s.error
                    return False, s.error
                self.driver_src = s
            return True, "driver camera opened (local processing only)"
        if view not in self.views:
            return False, "Unknown view"
        v = self.views[view]
        with self.lock:
            if v.src:
                v.src.release()
            v.src, v.error, v.tracker, v.last = None, None, Tracker(), None
            if str(source).strip() == "":
                return True, "stopped"
            s = VideoSource(source, mirror=self.cfg.get("mirror_webcam", False))
            if not s.ok:
                v.error = s.error
                return False, s.error
            v.src = s
        return True, "opened"

    def inject_scenario_event(self, event, ttl=5.0):
        with self.lock:
            self.injected_events.append((time.time() + ttl, event))

    def queue_spoken(self, alert_obj):
        if alert_obj:
            with self.lock:
                self.pending_spoken.append(alert_obj)

    def start(self):
        self.running = True
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        self.detector = Detector(self.cfg)
        self.detector_status = self.detector.status
        ema = None
        last_step_end = None
        while self.running:
            t0 = time.time()
            try:
                self.step()
            except Exception:
                traceback.print_exc()
            now_end = time.time()
            dt = now_end - t0
            ema = dt if ema is None else 0.9 * ema + 0.1 * dt
            self.perf["frame_ms"] = round(ema * 1000, 1)
            # Report actual measured AI-processed frames/sec (never inflated by empty loop ticks!)
            with self.lock:
                self._frame_times = [x for x in self._frame_times if now_end - x <= 2.5]
                n_ai = len(self._frame_times)
                span = (now_end - self._frame_times[0]) if n_ai >= 2 else 0.0
            if n_ai >= 2 and span > 0.2:
                self.perf["fps"] = round((n_ai - 1) / span, 1)
            else:
                self.perf["fps"] = 0.0
            last_step_end = now_end
            time.sleep(max(0.0, 1.0 / max(1, self.cfg["target_fps"]) - dt))

    def step(self):
        cfg = self.cfg = config.get()
        sens = self.sensors.read(allow_sim=bool(cfg.get("sim_sensors", True)))
        gps = sens.get("gps")
        last_known_gps = sens.get("gps_last_known")

        views_out, events, primary, det_ms, t_cap = {}, [], None, [], time.time()
        now_step = time.time()
        for name, v in self.views.items():
            src = v.src
            b_res = self.browser_results.get(name)
            browser_live = b_res is not None and (now_step - b_res.get("ts", 0)) < 2.5
            out = {
                "active": False, "source": src.source if src else None, "source_kind": "OFF",
                "error": v.error, "jpeg": "", "objects": [], "hazards": [], "w": 0, "h": 0,
            }
            if browser_live and not src:
                # Live browser webcam drives this view cleanly without double-encoding video!
                out.update({
                    "active": True,
                    "source": "Browser Webcam",
                    "source_kind": "LIVE",
                    "objects": b_res["objects"],
                    "hazards": b_res["hazards"],
                    "w": b_res["w"],
                    "h": b_res["h"],
                    "weather": b_res["weather"],
                })
                det_ms.append(b_res.get("detect_ms", 0.0))
                events += b_res.get("events", [])
                if primary is None or name == "front":
                    primary = (name, b_res["weather"])
            elif src:
                frame, t = src.read()
                if frame is not None:
                    t_cap = min(t_cap, time.time())
                    if src.looped:
                        v.tracker = Tracker()
                    fw = cfg["frame_width"]
                    frame = cv2.resize(frame, (fw, int(frame.shape[0] * fw / frame.shape[1])))
                    td = time.time()
                    dets = self.detector.detect(frame, cfg["conf"]) if self.detector else []
                    det_done = time.time()
                    det_ms.append((det_done - td) * 1000)
                    with self.lock:
                        self._frame_times.append(det_done)
                        self._frame_times = [x for x in self._frame_times if det_done - x <= 2.5]
                    dets = v.tracker.update(dets, t)
                    wx = weather_mod.analyze(frame)
                    objs, evs = fusion.analyze_view(name, frame, dets, t, cfg, wx)
                    hz = []
                    if name == "front" and self.detector:
                        hz = self.detector.detect_hazards(frame)
                        if not hz and cfg.get("heuristic_hazards", True):
                            hz = v.heur.detect(frame, [o["bbox"] for o in objs])
                        evs += fusion.hazard_events(hz, cfg)
                        self.road_memory.record(hz, name, gps, cfg)
                    if primary is None or name == "front":
                        primary = (name, wx)
                    h, w = frame.shape[:2]
                    q = 72 if name == "front" else 55
                    img = frame if name == "front" else cv2.resize(frame, (320, int(h * 320 / w)))
                    sc = img.shape[1] / w
                    if name != "front":
                        for o in objs:
                            o["bbox"] = [round(b * sc) for b in o["bbox"]]
                        for hh in hz:
                            hh["bbox"] = [round(b * sc) for b in hh["bbox"]]
                    skind = "LIVE" if src.kind in ("webcam", "stream") else "RECORDED"
                    out.update({
                        "active": True, "source_kind": skind, "jpeg": b64jpg(img, q), "objects": objs, "hazards": hz,
                        "w": img.shape[1], "h": img.shape[0], "weather": wx,
                    })
                    events += evs
                    v.last = out
            views_out[name] = out

        # Weather adaptation events
        if primary:
            events += fusion.weather_events(primary[1])

        # Radar & IMU braking events
        events += fusion.radar_events(sens.get("radar", {}))
        imu = sens.get("imu")
        if imu and imu.get("hard_brake"):
            events.append(fusion.ev("hard_brake", "all", 1, 1, 0.9, "imu", src="SIM-IMU"))

        # Road memory advance warnings
        nearby_hz, mem_evs = self.road_memory.approach_events(gps, cfg)
        events += mem_evs

        # Optional local driver attention monitor (lower priority than immediate collision warnings)
        driver_frame = None
        if self.driver_src is not None:
            df, _ = self.driver_src.read()
            if df is not None:
                driver_frame = df
        b_drv = self.browser_frames.get("driver")
        if b_drv and (now_step - b_drv[1]) < 2.5 and driver_frame is None:
            drv_state = self.driver_monitor.last_status
        else:
            drv_state = self.driver_monitor.analyze(driver_frame)
        if drv_state.get("indicator"):
            lvl = 2 if drv_state["indicator"] == "driver_drowsy" else 1
            events.append(fusion.ev(
                drv_state["indicator"], "all", 2, lvl, 0.65, "driver",
                src="SIM-DMS" if drv_state.get("simulated") else "LOCAL-DMS",
                stage="POTENTIAL_HAZARD", reason=drv_state.get("message"),
            ))

        # Active scenario-injected events (explicitly labelled SIM-SCENARIO / SIM-V2X)
        now = time.time()
        with self.lock:
            self.injected_events = [(exp, e) for (exp, e) in self.injected_events if exp > now]
            for _, e in self.injected_events:
                events.append(e)

        # Automatic Accident Detection (multi-signal + camera corroboration)
        crash_det = self.accident.assess(imu, events)
        if crash_det:
            if crash_det.get("triggered"):
                self.emergency.handle_detection(crash_det, gps, last_known_gps, cfg, alert_mgr=self.alerts)
                self.last_crash_note = {
                    "ts": now, "tier": crash_det["tier"], "type": crash_det["accident_type"],
                    "confidence": crash_det["confidence"], "message": ", ".join(crash_det.get("reasons", [])),
                }
            elif crash_det.get("tier") == "rejected_road_bump":
                self.last_crash_note = {
                    "ts": now, "tier": "rejected_road_bump", "type": "none",
                    "confidence": crash_det["confidence"], "message": crash_det["reason"],
                }

        # Auto-escalate expired uncertain-event verification window
        self.emergency.tick(gps, last_known_gps, cfg, alert_mgr=self.alerts)

        # Process voice alerts + any direct emergency alerts queued
        spoken = self.alerts.process(events, t_cap, cfg) if events else []
        with self.lock:
            if self.pending_spoken:
                spoken = self.pending_spoken + spoken
                self.pending_spoken = []

        # Include newly emitted direct emergency alerts from self.alerts.log
        if self.alerts.log and not spoken:
            latest = self.alerts.log[0]
            if latest["priority"] >= 5 and now - latest["ts"] < 0.35:
                spoken = [latest]

        if spoken:
            self.perf["alert_latency_ms"] = spoken[0]["latency_ms"]
        if det_ms:
            self.perf["detect_ms"] = round(sum(det_ms) / len(det_ms), 1)

        # Overall hazard level & understandable severity labels
        level = max([e["level"] for e in events], default=0)
        if self.emergency.mode == "EMERGENCY":
            level = 3
        severity_map = {0: "NORMAL", 1: "LOW", 2: "MEDIUM", 3: "HIGH"}
        if level >= 3 and any(e.get("priority", 0) >= 4 for e in events):
            severity_name = "CRITICAL"
        else:
            severity_name = severity_map.get(level, "NORMAL")
        if self.emergency.mode == "EMERGENCY":
            severity_name = "CRITICAL"
        top = max(events, key=lambda e: (e["priority"], e["level"]), default=None)
        zones = {
            z: {
                "level": max([e["level"] for e in events if e["zone"] == z], default=0),
                "active": bool(views_out[z]["active"]) or (z in sens.get("radar", {})),
                "source_kind": views_out[z].get("source_kind", "OFF"),
            }
            for z in VIEWS
        }
        max_prob = max([e["collision_prob"] for e in events if e.get("collision_prob") is not None], default=None)
        stage_rank = {"OBJECT_DETECTED": 0, "POTENTIAL_HAZARD": 1, "COLLISION_RISK_PREDICTED": 2, "HIGH_PRIORITY_WARNING": 3}
        top_stage = max(
            [e.get("stage", "OBJECT_DETECTED") for e in events],
            key=lambda st: stage_rank.get(st, 0),
            default="OBJECT_DETECTED",
        )

        self.seq += 1
        state = {
            "seq": self.seq,
            "ts": now,
            "views": views_out,
            "level": level,
            "level_name": "EMERGENCY" if self.emergency.mode == "EMERGENCY" else severity_name,
            "severity_name": severity_name,
            "top": top,
            "events": events,
            "predictive": {
                "stage": top_stage,
                "max_collision_prob": max_prob,
            },
            "zones": zones,
            "alerts": spoken,
            "log": list(self.alerts.log)[:18],
            "sensors": sens,
            "driver": drv_state,
            "nearby_hazards": nearby_hz,
            "emergency": self.emergency.state(),
            "last_crash_note": self.last_crash_note,
            "v2x_recent": self.v2x.recent(limit=8),
            "perf": self.perf,
            "detector": self.detector_status,
            "languages": messages.languages(),
            "cfg": {
                "volume": cfg["volume"],
                "speech_rate": cfg.get("speech_rate", 1.05),
                "mute": cfg["mute"],
                "lang": cfg["lang"],
                "sim_sensors": cfg["sim_sensors"],
                "heuristic_hazards": cfg["heuristic_hazards"],
                "network_available": cfg.get("network_available", True),
                "road_memory_alerts": cfg.get("road_memory_alerts", True),
                "emergency_test_mode": cfg.get("emergency_test_mode", True),
                "emergency_number": cfg.get("emergency_number", "112"),
                "ambulance_number": cfg.get("ambulance_number", "108"),
                "emergency_webhook_url": cfg.get("emergency_webhook_url", ""),
            },
        }
        self.state = state
        self.state_json = json.dumps(state)


engine = Engine()
