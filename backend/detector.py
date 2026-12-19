import os, urllib.request
import numpy as np, cv2
from .config import ROOT

WEIGHTS_URL = "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt"
COCO = {
    0: ("person", "pedestrian"), 1: ("bicycle", "twowheeler"), 2: ("car", "vehicle"),
    3: ("motorcycle", "twowheeler"), 5: ("bus", "vehicle"), 7: ("truck", "vehicle"),
    9: ("traffic light", "signal"), 11: ("stop sign", "sign"),
    15: ("cat", "animal"), 16: ("dog", "animal"), 17: ("horse", "animal"),
    18: ("sheep", "animal"), 19: ("cow", "animal"), 20: ("elephant", "animal"),
    13: ("bench", "obstacle"), 24: ("backpack", "obstacle"), 26: ("handbag", "obstacle"),
    28: ("suitcase", "obstacle"), 56: ("chair", "obstacle"), 58: ("potted plant", "obstacle"),
}
HAZARD_NAMES = {
    "pothole": "pothole", "potholes": "pothole",
    "speed_breaker": "speed_breaker", "speed-breaker": "speed_breaker",
    "speedbump": "speed_breaker", "speed_bump": "speed_breaker", "bump": "speed_breaker",
    "crack": "crack", "cracks": "crack", "road_crack": "crack",
    "alligator_crack": "road_damaged", "damaged_road": "road_damaged", "road_damage": "road_damaged",
    "waterlogging": "waterlogging", "puddle": "waterlogging", "flood": "waterlogging",
    "debris": "debris", "fallen_object": "debris", "obstruction": "debris",
    "uneven_surface": "uneven_surface", "loose_gravel": "loose_gravel", "gravel": "loose_gravel",
}


class Detector:
    def __init__(self, cfg):
        self.status = "LOADING"
        self.model = None
        self.hz_model = None
        self.hog = None
        self.imgsz = cfg["imgsz"]
        self._load(cfg)

    def _load(self, cfg):
        path = cfg["model_path"]
        try:
            from ultralytics import YOLO
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                urllib.request.urlretrieve(WEIGHTS_URL, path)
            self.model = YOLO(path)
            self.model.predict(np.zeros((64, 64, 3), np.uint8), verbose=False)
            self.status = "YOLOv8n (COCO)"
            hp = cfg["hazard_model_path"]
            if os.path.exists(hp):
                self.hz_model = YOLO(hp)
                self.status += " + road-hazard model"
        except Exception as e:
            self.model = None
            if hasattr(cv2, "HOGDescriptor") and hasattr(cv2, "HOGDescriptor_getDefaultPeopleDetector"):
                self.hog = cv2.HOGDescriptor()
                self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
                self.status = "FALLBACK: OpenCV HOG (pedestrians only) - " + str(e)[:60]
            else:
                self.hog = None
                self.status = "FALLBACK: No AI model loaded (install ultralytics) - " + str(e)[:60]

    def detect(self, frame, conf):
        out = []
        if self.model is not None:
            r = self.model.predict(frame, imgsz=self.imgsz, conf=conf, verbose=False, classes=list(COCO.keys()))[0]
            for b in r.boxes:
                cid = int(b.cls[0])
                label, group = COCO[cid]
                out.append({"label": label, "group": group, "conf": float(b.conf[0]),
                            "bbox": [float(v) for v in b.xyxy[0].tolist()]})
        elif self.hog is not None:
            rects, w = self.hog.detectMultiScale(frame, winStride=(8, 8), scale=1.05)
            for (x, y, ww, hh), s in zip(rects, np.ravel(w)):
                out.append({"label": "person", "group": "pedestrian", "conf": float(min(0.9, max(0.3, s / 2))),
                            "bbox": [float(x), float(y), float(x + ww), float(y + hh)]})
        return out

    def detect_hazards(self, frame):
        out = []
        if self.hz_model is None:
            return out
        r = self.hz_model.predict(frame, imgsz=self.imgsz, conf=0.45, verbose=False)[0]
        H, W = frame.shape[:2]
        for b in r.boxes:
            name = str(r.names[int(b.cls[0])]).lower().strip()
            if name in HAZARD_NAMES:
                box = [float(v) for v in b.xyxy[0].tolist()]
                area_frac = ((box[2] - box[0]) * (box[3] - box[1])) / max(1, W * H)
                sev = "high" if area_frac > 0.05 else ("medium" if area_frac > 0.015 else "low")
                out.append({"type": HAZARD_NAMES[name], "conf": float(b.conf[0]),
                            "origin": "model", "severity": sev, "bbox": box})
        return out
