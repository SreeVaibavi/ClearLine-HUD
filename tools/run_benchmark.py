"""Offline benchmark. Usage: python tools/run_benchmark.py video.mp4 [--view front] [--out results.json]
Reports measured FPS, per-frame detection time, alert latency and the event log (rising edges) on YOUR hardware and YOUR video.
Precision/recall need ground truth: see tools/evaluate.py."""
import os, sys, json, time, argparse
os.environ.setdefault("CLEARLINE_DB", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "benchmark.db"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2, numpy as np
from backend import config, fusion, weather
from backend.alerts import AlertManager
from backend.detector import Detector
from backend.road_hazards import HeuristicHazards
from backend.tracker import Tracker

ap = argparse.ArgumentParser()
ap.add_argument("video"); ap.add_argument("--view", default="front"); ap.add_argument("--out", default="benchmark_results.json")
a = ap.parse_args()
cfg = config.get()
det = Detector(cfg)
cap = cv2.VideoCapture(a.video)
fps = cap.get(cv2.CAP_PROP_FPS) or 30
tr, heur, am = Tracker(), HeuristicHazards(), AlertManager()
det_ms, lat, confs, loop_ms, log, active = [], [], [], [], [], set()
i, T0 = 0, time.time()
while True:
    ok, frame = cap.read()
    if not ok:
        break
    t0 = time.time()
    fw = cfg["frame_width"]
    frame = cv2.resize(frame, (fw, int(frame.shape[0] * fw / frame.shape[1])))
    td = time.time(); dets = det.detect(frame, cfg["conf"]); det_ms.append((time.time() - td) * 1000)
    t = i / fps
    dets = tr.update(dets, t)
    wx = weather.analyze(frame)
    objs, evs = fusion.analyze_view(a.view, frame, dets, t, cfg, wx)
    if a.view == "front":
        hz = det.detect_hazards(frame) or (heur.detect(frame, [o["bbox"] for o in objs]) if cfg["heuristic_hazards"] else [])
        evs += fusion.hazard_events(hz, cfg)
    evs += fusion.weather_events(wx)
    confs += [o["conf"] for o in objs]
    keys = {e["key"] for e in evs}
    for e in evs:
        if e["key"] not in active:
            log.append({"t": round(t, 2), "code": e["code"], "zone": e["zone"], "level": e["level"]})
    active = keys
    for s in am.process(evs, t0, cfg):
        lat.append(s["latency_ms"])
    loop_ms.append((time.time() - t0) * 1000)
    i += 1
wall = time.time() - T0
pct = lambda v, p: round(float(np.percentile(v, p)), 1) if v else None
res = {"video": a.video, "frames": i, "video_fps": round(fps, 1), "wall_s": round(wall, 1), "processing_fps": round(i / wall, 2),
       "detect_ms_mean": round(float(np.mean(det_ms)), 1) if det_ms else None, "detect_ms_p95": pct(det_ms, 95),
       "loop_ms_mean": round(float(np.mean(loop_ms)), 1) if loop_ms else None,
       "alert_latency_ms_mean": round(float(np.mean(lat)), 1) if lat else None, "alert_latency_ms_p95": pct(lat, 95),
       "mean_detection_confidence": round(float(np.mean(confs)), 3) if confs else None, "spoken_alerts": len(lat),
       "model": det.status, "event_log": log}
json.dump(res, open(a.out, "w"), indent=2)
print(json.dumps({k: v for k, v in res.items() if k != "event_log"}, indent=2)); print("events (rising edges):", len(log), "->", a.out)
