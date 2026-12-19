import numpy as np
from .road_hazards import signal_color
from . import predictive

REAL_H = {"person": 1.7, "bicycle": 1.5, "motorcycle": 1.4, "car": 1.5, "bus": 3.2, "truck": 3.2}
LEVELS = ["GREEN", "YELLOW", "ORANGE", "RED"]


def ev(code, zone, priority, level, conf, label=None, speak=True, src="CAMERA",
       stage=None, collision_prob=None, reason=None):
    return {
        "key": f"{code}:{zone}",
        "code": code,
        "zone": zone,
        "priority": priority,
        "level": level,
        "conf": round(float(conf), 2),
        "label": label,
        "speak": speak,
        "source": src,
        "stage": stage or (
            predictive.STAGE_WARNING if level >= 3
            else predictive.STAGE_PREDICTED if level == 2
            else predictive.STAGE_POTENTIAL if level == 1
            else predictive.STAGE_DETECTED
        ),
        "collision_prob": collision_prob,
        "reason": reason,
    }


def closing_speed(hist):
    if len(hist) < 4:
        return None
    t_end = hist[-1][0]
    pts = [p for p in hist if p[0] >= t_end - 1.2]
    if len(pts) < 4 or pts[-1][0] - pts[0][0] < 0.5:
        return None
    t = np.array([p[0] for p in pts]) - pts[0][0]
    d = np.array([p[1] for p in pts])
    return float(-np.polyfit(t, d, 1)[0])


def assess(o, view, lo, hi, cx, area, H, ttc_mult=1.0):
    g, dist, ttc, cl, vc = o["group"], o["dist"], o["ttc"], o["closing"] or 0.0, o["very_close"]
    label = o.get("label", "")
    inpath = lo <= cx <= hi
    if view == "front":
        if g == "vehicle" and inpath:
            if vc or (dist and dist < 5) or (ttc and ttc < 2.0 * ttc_mult):
                return "front_collision", 4, 3
            if (ttc and ttc < 4.0 * ttc_mult) or (dist and dist < 12 and cl > 0.5):
                return "front_vehicle", 3, 2
        if g == "pedestrian" and lo - 0.08 <= cx <= hi + 0.08:
            if vc or (dist and dist < 8) or (ttc and ttc < 2.5 * ttc_mult):
                return "ped_risk", 4, 3
            if dist and dist < 25:
                return "ped_ahead", 3, 2
            if dist and dist < 45:
                return "ped_ahead", 2, 1
        if g == "twowheeler" and inpath:
            if vc or (dist and dist < 7) or (ttc and ttc < 2.5 * ttc_mult):
                return "front_collision", 4, 3
            if (dist and dist < 25) or (ttc and ttc < 4.0 * ttc_mult):
                return "two_front", 3, 2
        if g == "animal" and inpath and area > 0.02:
            return "animal", 3, 2
        if g == "obstacle" and inpath and o["bbox"][3] > 0.6 * H and area > 0.01:
            return "obstacle", 3, 2
    elif view == "rear":
        if g in ("vehicle", "twowheeler"):
            if (ttc and ttc < 3.0 * ttc_mult and cl > 1.5) or (vc and cl > 0.5):
                code = "rear_truck_fast" if label in ("truck", "bus") and cl > 2.2 else "rear_collision"
                return code, 4, 3
            if (ttc and ttc < 5.0 * ttc_mult and cl > 1.0) or (dist and dist < 10 and cl > 0.5):
                if g == "twowheeler":
                    return "two_rear", 3, 2
                return ("rear_truck_fast" if label in ("truck", "bus") and cl > 2.0 else "rear_collision"), 3, 2
    elif view in ("left", "right"):
        if g in ("vehicle", "twowheeler"):
            near = (dist and dist < 12) or area > 0.06
            if ttc and ttc < 1.5 * ttc_mult and near:
                return "side_collision", 4, 3
            if near:
                return ("two_" + view if g == "twowheeler" else "blind_" + view), 3, 2
    return None


def analyze_view(view, frame, dets, t, cfg, weather):
    H, W = frame.shape[:2]
    lo, hi = cfg["corridor"]
    minconf = 0.4 + weather.get("conf_penalty", 0.0)
    ttc_mult = weather.get("adaptation", {}).get("ttc_margin_mult", 1.0)
    objs, events, best_sig, stop_seen = [], [], None, None

    for d in dets:
        tr = d["track"]
        x1, y1, x2, y2 = tr.bbox
        bw, bh = x2 - x1, y2 - y1
        cx, area = (x1 + x2) / 2 / W, bw * bh / (W * H)
        trunc = y2 >= H - 3 or y1 <= 2
        o = {
            "id": tr.id,
            "label": d["label"],
            "group": d["group"],
            "conf": round(tr.conf, 2),
            "bbox": [round(v) for v in tr.bbox],
            "dist": None,
            "closing": None,
            "ttc": None,
            "level": 0,
            "very_close": bool(area > 0.30 or (trunc and area > 0.15)),
            "in_path": bool(lo <= cx <= hi),
            "stage": predictive.STAGE_DETECTED,
            "collision_prob": None,
            "pred_reason": None,
            "moving_into_path": False,
        }
        if d["label"] in REAL_H and not trunc and bh > 8:
            dist = REAL_H[d["label"]] * cfg["assumed_focal_ratio"] * H / bh
            tr.hist.append((t, dist))
            cl = closing_speed(tr.hist)
            o["dist"] = round(dist, 1)
            if cl is not None:
                o["closing"] = round(cl, 1)
                if cl > 0.5:
                    o["ttc"] = round(dist / cl, 1)
        if d["group"] == "signal" and view == "front":
            col = signal_color(frame[max(0, int(y1)):int(y2), max(0, int(x1)):int(x2)])
            o["signal"] = col
            if col != "unknown" and (best_sig is None or area > best_sig[0]):
                best_sig = (area, col, tr.conf)
        if d["group"] == "sign" and d["label"] == "stop sign" and view == "front" and area > 0.004:
            stop_seen = tr.conf

        mature = tr.age >= cfg["min_track_age"] and tr.conf >= minconf
        pred = predictive.evaluate_object(o, tr, view, lo, hi, W, H, ttc_margin_mult=ttc_mult) if mature else None
        if pred:
            o["stage"] = pred["stage"]
            o["collision_prob"] = pred["collision_prob"]
            o["pred_reason"] = pred["reason"]
            o["moving_into_path"] = pred["moving_into_path"]
            o["lateral_vel"] = pred["lateral_vel"]

        r = assess(o, view, lo, hi, cx, area, H, ttc_mult=ttc_mult) if mature else None
        if r:
            code, pri, lvl = r
            o["level"] = lvl
            events.append(ev(
                code, view, pri, lvl, tr.conf, d["label"],
                stage=pred["stage"] if pred else None,
                collision_prob=pred["collision_prob"] if pred else None,
                reason=pred["reason"] if pred else None,
            ))
        elif pred and pred["pred_code"] and pred["stage"] == predictive.STAGE_PREDICTED:
            o["level"] = max(o["level"], 2)
            events.append(ev(
                pred["pred_code"], view, 3, 2, tr.conf, d["label"],
                stage=pred["stage"], collision_prob=pred["collision_prob"], reason=pred["reason"],
            ))
        objs.append(o)

    if best_sig and best_sig[1] != "unknown":
        col = best_sig[1]
        events.append(ev(
            "signal_" + col, "front", 2 if col != "green" else 1,
            {"red": 2, "yellow": 1, "green": 0}[col], best_sig[2],
            "traffic light", speak=(col != "green"), stage=predictive.STAGE_POTENTIAL if col != "green" else predictive.STAGE_DETECTED,
        ))
    if stop_seen is not None:
        events.append(ev("sign_stop", "front", 2, 1, stop_seen, "stop sign", speak=True, stage=predictive.STAGE_POTENTIAL))

    return objs, events


def hazard_events(hazards, cfg):
    out = []
    for h in hazards:
        t = h["type"]
        is_model = h.get("origin") == "model"
        if t == "pothole":
            code, lvl = ("pothole", 2) if is_model else ("pothole_possible", 1)
        elif t == "speed_breaker":
            code, lvl = "speed_breaker", (2 if is_model else 1)
        elif t in ("crack", "uneven_surface", "loose_gravel"):
            code, lvl = "crack", (2 if is_model else 1)
        elif t == "waterlogging":
            code, lvl = "waterlogging", (2 if is_model else 1)
        elif t in ("debris", "road_damaged"):
            code, lvl = ("debris" if t == "debris" else "road_damaged"), 2 if is_model else 1
        else:
            code, lvl = "crossing", 1
        out.append(ev(
            code, "front", 2, lvl, h["conf"], t,
            src="MODEL" if is_model else "HEURISTIC",
            stage=predictive.STAGE_POTENTIAL,
            reason=f"{t.replace('_', ' ')} ({h.get('severity', 'medium')} severity, {h.get('origin', 'heuristic')})",
        ))
    return out


def radar_events(radar):
    out = []
    for zone, r in radar.items():
        d, v = r["dist_m"], r["rel_speed_ms"]
        obj_type = r.get("obj_type", "vehicle")
        ttc = d / v if v > 0.1 else None
        if (ttc and ttc < 2.5) or d < 6:
            code = "rear_truck_fast" if (zone == "rear" and obj_type == "truck") else "radar_" + zone
            out.append(ev(code, zone, 4, 3, 0.9, f"radar {obj_type}", src="SIM-RADAR",
                          stage=predictive.STAGE_WARNING, reason=f"SIM radar {obj_type} {d:.1f}m, closing {v:.1f}m/s"))
        elif ttc and ttc < 5:
            code = "rear_truck_fast" if (zone == "rear" and obj_type == "truck") else "radar_" + zone
            out.append(ev(code, zone, 3, 2, 0.9, f"radar {obj_type}", src="SIM-RADAR",
                          stage=predictive.STAGE_PREDICTED, reason=f"SIM radar {obj_type} closing (TTC ~{ttc:.1f}s)"))
        elif d < 30:
            out.append(ev("radar_" + zone, zone, 2, 1, 0.9, f"radar {obj_type}", src="SIM-RADAR",
                          stage=predictive.STAGE_POTENTIAL))
    return out


def weather_events(w):
    if not w["reliable"]:
        return [ev("vis_unreliable", "all", 2, 2, 0.8, "visibility", src="CAMERA",
                   reason=w.get("adaptation", {}).get("advisory"))]
    if w["visibility"] < 45:
        return [ev("low_visibility", "all", 2, 1, 0.8, "visibility", src="CAMERA",
                   reason=w.get("adaptation", {}).get("advisory"))]
    return []
