"""AI Predictive Hazard Detection Engine.

Explicitly distinguishes four stages:
  1. OBJECT_DETECTED         — object seen; insufficient risk indicators for a hazard.
  2. POTENTIAL_HAZARD        — vulnerable road user / obstacle / approaching vehicle warrants caution.
  3. COLLISION_RISK_PREDICTED — kinematic trend (closing speed, lateral cut-in, or TTC) indicates rising risk.
  4. HIGH_PRIORITY_WARNING   — imminent collision risk requiring immediate driver action.

Never fabricates distances, speeds, TTC, or collision probability when tracking history is insufficient.
"""
import numpy as np

STAGE_DETECTED = "OBJECT_DETECTED"
STAGE_POTENTIAL = "POTENTIAL_HAZARD"
STAGE_PREDICTED = "COLLISION_RISK_PREDICTED"
STAGE_WARNING = "HIGH_PRIORITY_WARNING"

STAGE_ORDER = {
    STAGE_DETECTED: 0,
    STAGE_POTENTIAL: 1,
    STAGE_PREDICTED: 2,
    STAGE_WARNING: 3,
}


def lateral_velocity(pos_hist, frame_w):
    """Estimate normalized lateral velocity (fraction of frame width per second) over recent ~1.2s."""
    if not pos_hist or len(pos_hist) < 4:
        return None
    t_end = pos_hist[-1][0]
    pts = [p for p in pos_hist if p[0] >= t_end - 1.2]
    if len(pts) < 4 or pts[-1][0] - pts[0][0] < 0.35:
        return None
    t = np.array([p[0] for p in pts]) - pts[0][0]
    cx = np.array([p[1] / max(1.0, frame_w) for p in pts])
    return float(np.polyfit(t, cx, 1)[0])


def evaluate_object(obj, track, view, lo, hi, W, H, ttc_margin_mult=1.0):
    """Compute predictive trajectory & risk assessment for a single tracked object."""
    cx = (obj["bbox"][0] + obj["bbox"][2]) / 2.0 / max(1.0, W)
    lv = lateral_velocity(getattr(track, "pos_hist", None), W)
    dist = obj.get("dist")
    closing = obj.get("closing")
    ttc = obj.get("ttc")
    group = obj.get("group")
    label = obj.get("label")
    in_path = bool(lo <= cx <= hi)

    # Check if object is moving laterally TOWARDS the center corridor
    moving_into_path = False
    pred_cx_1s = None
    if lv is not None:
        pred_cx_1s = cx + lv * 1.0
        if not in_path:
            if cx < lo and lv > 0.05 and pred_cx_1s >= lo - 0.05:
                moving_into_path = True
            elif cx > hi and lv < -0.05 and pred_cx_1s <= hi + 0.05:
                moving_into_path = True

    stage = STAGE_DETECTED
    prob = None
    reason = "Object detected"
    pred_code = None

    # Only compute probability when sufficient kinematic data is present
    has_kinematics = (track.age >= 4) and (
        (ttc is not None) or (closing is not None and dist is not None) or (moving_into_path and dist is not None)
    )

    if has_kinematics:
        score = 0.0
        if ttc is not None:
            adj_ttc = ttc / max(1.0, ttc_margin_mult)
            if adj_ttc < 1.8:
                score += 0.58
            elif adj_ttc < 3.0:
                score += 0.42
            elif adj_ttc < 4.5:
                score += 0.28
            elif adj_ttc < 6.5:
                score += 0.14
        if dist is not None:
            if dist < 6:
                score += 0.30
            elif dist < 12:
                score += 0.20
            elif dist < 22:
                score += 0.10
        if closing is not None and closing > 0.5:
            score += min(0.22, closing * 0.03)
        if group in ("pedestrian", "twowheeler"):
            score += 0.12
        if in_path:
            score += 0.10
        elif moving_into_path:
            score += 0.14
        else:
            score *= 0.45
        prob = round(min(0.96, max(0.05, score)), 2)

    if view == "front":
        if moving_into_path and group == "pedestrian" and (dist is None or dist < 30):
            stage = STAGE_PREDICTED
            pred_code = "ped_crossing_intent"
            reason = "Pedestrian moving laterally toward vehicle path"
        elif moving_into_path and group == "twowheeler" and (dist is None or dist < 30):
            stage = STAGE_PREDICTED
            pred_code = "two_wheeler_cutin"
            reason = "Two-wheeler entering vehicle path"
        elif in_path and ttc is not None:
            if ttc < 2.2 * ttc_margin_mult or (dist is not None and dist < 6):
                stage = STAGE_WARNING
                reason = f"Imminent path conflict (TTC ~{ttc:.1f}s)"
            elif ttc < 4.5 * ttc_margin_mult:
                stage = STAGE_PREDICTED
                pred_code = "collision_predicted"
                reason = f"Closing trajectory in path (TTC ~{ttc:.1f}s)"
            elif group in ("pedestrian", "twowheeler"):
                stage = STAGE_POTENTIAL
                reason = "Vulnerable road user in corridor"
        elif in_path and group in ("pedestrian", "twowheeler") and dist is not None and dist < 28:
            stage = STAGE_POTENTIAL
            reason = "Vulnerable road user ahead"
    elif view == "rear":
        if label in ("truck", "bus") and closing is not None and closing > 2.2 and (ttc is not None and ttc < 5.0 * ttc_margin_mult):
            stage = STAGE_WARNING if ttc < 3.0 * ttc_margin_mult else STAGE_PREDICTED
            pred_code = "rear_truck_fast"
            reason = f"Heavy vehicle ({label}) closing fast from behind"
        elif closing is not None and closing > 1.2 and ttc is not None and ttc < 5.0 * ttc_margin_mult:
            stage = STAGE_WARNING if ttc < 2.8 * ttc_margin_mult else STAGE_PREDICTED
            reason = f"Rear closing risk (TTC ~{ttc:.1f}s)"
        elif dist is not None and dist < 12 and (closing or 0) > 0.3:
            stage = STAGE_POTENTIAL
            reason = "Vehicle following closely behind"
    elif view in ("left", "right"):
        if moving_into_path and group in ("vehicle", "twowheeler"):
            stage = STAGE_PREDICTED
            reason = f"{label} moving toward ego lane from {view}"
        elif dist is not None and dist < 12:
            stage = STAGE_POTENTIAL
            reason = f"Object in {view} proximity / blind spot"

    return {
        "stage": stage,
        "collision_prob": prob,
        "lateral_vel": round(lv, 3) if lv is not None else None,
        "moving_into_path": moving_into_path,
        "pred_cx_1s": round(pred_cx_1s, 3) if pred_cx_1s is not None else None,
        "reason": reason,
        "pred_code": pred_code,
        "data_sufficient": has_kinematics,
    }
