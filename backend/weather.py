import numpy as np, cv2


def analyze(frame):
    h, w = frame.shape[:2]
    s = cv2.resize(frame, (320, max(1, int(320 * h / w))))
    gray = cv2.cvtColor(s, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(s, cv2.COLOR_BGR2HSV)
    mean_v = float(hsv[..., 2].mean())
    contrast = float(gray.std())
    dark = cv2.erode(s.min(axis=2), np.ones((9, 9), np.uint8))
    dc = float(dark.mean())
    cond, penalty = [], 0.0

    night = mean_v < 35
    low_light = mean_v < 60
    if night:
        cond.append("LOW LIGHT")
        cond.append("NIGHT")
        penalty += (60 - mean_v) / 60 * 65
    elif low_light:
        cond.append("LOW LIGHT")
        penalty += (60 - mean_v) / 60 * 55

    fog = dc > 100 and contrast < 45 and mean_v > 90
    if fog:
        cond.append("FOG / HAZE")
        penalty += 35 + min(25, (100 - contrast) / 4)

    glare = float((gray >= 250).mean()) > 0.06
    if glare:
        cond.append("GLARE")
        penalty += 20

    top = gray[: int(gray.shape[0] * 0.65)]
    edges = cv2.Canny(top, 80, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 18, minLineLength=8, maxLineGap=2)
    streaks = 0
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            ang = abs(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
            ln = np.hypot(x2 - x1, y2 - y1)
            if 70 <= ang <= 110 and 8 <= ln <= 40:
                streaks += 1
    rain = streaks > 45 and contrast > 20
    if rain:
        cond.append("RAIN (EXPERIMENTAL)")
        penalty += 15

    # Specular reflection check on lower road region as a waterlogging hint when paired with rain/glare
    lower = hsv[int(hsv.shape[0] * 0.6):]
    reflective_ratio = float(((lower[..., 1] < 45) & (lower[..., 2] > 210)).mean())
    waterlog_risk = bool((rain and reflective_ratio > 0.04) or (reflective_ratio > 0.14 and contrast < 55))
    if waterlog_risk:
        cond.append("POSSIBLE WATERLOGGING (HINT)")
        penalty += 8

    vis = int(max(0, min(100, 100 - penalty)))
    reliable = vis >= 25
    conf_penalty = 0.12 if vis < 35 else (0.08 if vis < 45 else 0.0)
    # Adaptive safety margins when visibility drops
    ttc_margin_mult = 1.35 if vis < 40 else (1.2 if vis < 60 else 1.0)
    if not reliable:
        advisory = "Severe visibility degradation — detection reliability reduced. Reduce speed significantly."
        mode = "DEGRADED_CAUTION"
    elif vis < 50:
        advisory = "Poor visibility — expanded TTC warning margins and higher confidence filtering active."
        mode = "ADAPTIVE_ENHANCED"
    elif vis < 75:
        advisory = "Moderate visibility reduction — slightly wider warning margins active."
        mode = "ADAPTIVE_MODERATE"
    else:
        advisory = "Normal visibility — standard detection thresholds active."
        mode = "NORMAL"

    return {
        "visibility": vis,
        "conditions": cond or ["CLEAR"],
        "mean_brightness": round(mean_v, 1),
        "contrast": round(contrast, 1),
        "reliable": reliable,
        "conf_penalty": conf_penalty,
        "night": night,
        "low_light": low_light,
        "fog": fog,
        "glare": glare,
        "rain": rain,
        "waterlog_risk": waterlog_risk,
        "adaptation": {
            "mode": mode,
            "conf_gate_boost": conf_penalty,
            "ttc_margin_mult": ttc_margin_mult,
            "advisory": advisory,
        },
    }
