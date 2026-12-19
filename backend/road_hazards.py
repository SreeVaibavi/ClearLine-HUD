import numpy as np, cv2


def transitions(sig, min_amp):
    if sig.max() - sig.min() < min_amp:
        return 0
    thr = (sig.max() + sig.min()) / 2
    return int(np.abs(np.diff((sig > thr).astype(np.int8))).sum())


def signal_color(crop):
    if crop is None or crop.size == 0:
        return "unknown"
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    c = {
        "red": int((((h < 10) | (h > 170)) & (s > 100) & (v > 150)).sum()),
        "yellow": int(((h >= 15) & (h <= 35) & (s > 100) & (v > 150)).sum()),
        "green": int(((h >= 40) & (h <= 90) & (s > 80) & (v > 120)).sum()),
    }
    best = max(c, key=c.get)
    return best if c[best] >= max(4, 0.01 * crop.shape[0] * crop.shape[1]) else "unknown"


def _inside_any(ccx, ccy, exclude, pad=10):
    return any(b[0] - pad <= ccx <= b[2] + pad and b[1] - pad <= ccy <= b[3] + pad for b in exclude)


def _pothole_severity(frac, darkness_delta):
    if frac >= 0.035 or darkness_delta >= 75:
        return "high"
    if frac >= 0.015 or darkness_delta >= 50:
        return "medium"
    return "low"


class HeuristicHazards:
    """EXPERIMENTAL classical-CV road surface heuristics.
    Low confidence by design (<0.42). Always labelled 'heuristic'.
    Replace with a trained road-damage model at models/road_hazard.pt for production accuracy."""

    def __init__(self):
        self.seen = {}

    def _persist(self, key):
        self.seen[key] = self.seen.get(key, 0) + 1
        for k in list(self.seen):
            if k != key:
                self.seen[k] -= 0.25
                if self.seen[k] <= 0:
                    del self.seen[k]
        return self.seen[key]

    def detect(self, frame, exclude=()):
        H, W = frame.shape[:2]
        out = []
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)

        # 1. Speed breaker (yellow/white bands) & Pedestrian crossing (white stripes)
        y0, y1, x0, x1 = int(H * 0.60), int(H * 0.95), int(W * 0.38), int(W * 0.62)
        white = ((hsv[y0:y1, x0:x1, 1] < 40) & (hsv[y0:y1, x0:x1, 2] > 190)).astype(np.float32)
        yel = (
            (hsv[y0:y1, x0:x1, 0] >= 18) & (hsv[y0:y1, x0:x1, 0] <= 35)
            & (hsv[y0:y1, x0:x1, 1] > 110) & (hsv[y0:y1, x0:x1, 2] > 120)
        ).astype(np.float32)
        box = [x0, y0, x1, y1]
        ys = np.convolve(yel.mean(axis=1), np.ones(3) / 3, "same")
        ws = np.convolve(white.mean(axis=1), np.ones(3) / 3, "same")
        if transitions(ys, 0.25) >= 4 and self._persist("sb") >= 3:
            out.append({"type": "speed_breaker", "conf": 0.40, "origin": "heuristic",
                        "severity": "medium", "bbox": box})
        elif transitions(ws, 0.35) >= 6 and self._persist("zc") >= 3:
            out.append({"type": "crossing", "conf": 0.40, "origin": "heuristic",
                        "severity": "low", "bbox": box})

        # Road ROI for surface defects (exclude detected vehicles/pedestrians)
        ry0, ry1, rx0, rx1 = int(H * 0.55), int(H * 0.95), int(W * 0.20), int(W * 0.80)
        gray_roi = cv2.cvtColor(frame[ry0:ry1, rx0:rx1], cv2.COLOR_BGR2GRAY)
        roi = cv2.GaussianBlur(gray_roi, (7, 7), 0)
        ref = float(np.median(roi))

        # 2. Potholes (dark enclosed blobs distinct from objects)
        mask = ((roi < ref * 0.55) & (roi < ref - 25)).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cs:
            a = cv2.contourArea(c)
            frac = a / max(1, roi.size)
            if not (0.004 < frac < 0.08):
                continue
            hull = cv2.contourArea(cv2.convexHull(c))
            x, y, w, h = cv2.boundingRect(c)
            ccx, ccy = rx0 + x + w / 2, ry0 + y + h / 2
            if _inside_any(ccx, ccy, exclude):
                continue
            if hull > 0 and a / hull > 0.8 and 0.6 < w / max(h, 1) < 3.5:
                key = "ph%d_%d" % (x // 40, y // 40)
                if self._persist(key) >= 4:
                    patch = roi[y:y + h, x:x + w]
                    dd = ref - float(patch.mean()) if patch.size else 30.0
                    out.append({
                        "type": "pothole",
                        "conf": 0.35,
                        "origin": "heuristic",
                        "severity": _pothole_severity(frac, dd),
                        "bbox": [rx0 + x, ry0 + y, rx0 + x + w, ry0 + y + h],
                    })
                break

        # 3. Waterlogging (large low-saturation bright reflective patches on lower road)
        hsv_roi = hsv[ry0:ry1, rx0:rx1]
        wl_mask = ((hsv_roi[..., 1] < 32) & (hsv_roi[..., 2] > 215)).astype(np.uint8) * 255
        wl_mask = cv2.morphologyEx(wl_mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        wl_mask = cv2.morphologyEx(wl_mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        wl_cs, _ = cv2.findContours(wl_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in wl_cs:
            a = cv2.contourArea(c)
            frac = a / max(1, roi.size)
            if 0.06 < frac < 0.45:
                x, y, w, h = cv2.boundingRect(c)
                if _inside_any(rx0 + x + w / 2, ry0 + y + h / 2, exclude):
                    continue
                if w / max(h, 1) > 1.3 and self._persist("wl") >= 5:
                    out.append({
                        "type": "waterlogging",
                        "conf": 0.32,
                        "origin": "heuristic",
                        "severity": "medium" if frac < 0.16 else "high",
                        "bbox": [rx0 + x, ry0 + y, rx0 + x + w, ry0 + y + h],
                    })
                break

        # 4. Road surface cracks (thin high-contrast elongated dark structures)
        edges = cv2.Canny(gray_roi, 60, 150)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 28, minLineLength=35, maxLineGap=6)
        crack_segs = 0
        if lines is not None:
            for x1c, y1c, x2c, y2c in lines.reshape(-1, 4):
                ang = abs(np.degrees(np.arctan2(y2c - y1c, x2c - x1c)))
                # Exclude nearly horizontal lane stripes/speed breakers & vertical edges
                if 15 <= ang <= 75 or 105 <= ang <= 165:
                    if not _inside_any(rx0 + (x1c + x2c) / 2, ry0 + (y1c + y2c) / 2, exclude, pad=4):
                        crack_segs += 1
        if crack_segs >= 14 and self._persist("crack") >= 6:
            out.append({
                "type": "crack",
                "conf": 0.28,
                "origin": "heuristic",
                "severity": "low" if crack_segs < 24 else "medium",
                "bbox": [rx0, ry0, rx1, ry1],
            })

        return out
