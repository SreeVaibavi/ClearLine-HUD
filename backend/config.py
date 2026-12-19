import os, json, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

DEFAULTS = {
    "model_path": os.path.join(ROOT, "models", "yolov8n.pt"),
    "hazard_model_path": os.path.join(ROOT, "models", "road_hazard.pt"),
    "conf": 0.35,
    "imgsz": 480,
    "frame_width": 640,
    "target_fps": 12,
    "assumed_focal_ratio": 1.2,
    "corridor": [0.28, 0.72],
    "lang": "en",
    "volume": 1.0,
    "speech_rate": 1.05,
    "mute": False,
    "mirror_webcam": False,
    "heuristic_hazards": True,
    "sim_sensors": True,
    "driver_monitor": False,
    "v2x_enabled": True,
    "road_memory_alerts": True,
    "road_memory_radius_m": 120.0,
    "road_memory_merge_m": 25.0,
    "road_memory_stale_days": 7.0,
    "vehicle_id": "CL-VEH-001",
    "emergency_number": "112",
    "ambulance_number": "108",
    "emergency_test_mode": True,
    "emergency_verify_window_s": 10.0,
    "emergency_webhook_url": "",
    "network_available": True,
    "min_track_age": 3,
    "cooldown_s": {"5": 3.0, "4": 4.0, "3": 6.0, "2": 10.0, "1": 15.0},
}

_lock = threading.Lock()
_cfg = dict(DEFAULTS)
_path = os.path.join(DATA_DIR, "config.json")
if os.path.exists(_path):
    try:
        loaded = json.load(open(_path, encoding="utf-8"))
        _cfg.update(loaded)
        # Ensure cooldown_s has priority 5 key for emergency alerts
        if isinstance(_cfg.get("cooldown_s"), dict):
            cd = dict(DEFAULTS["cooldown_s"])
            cd.update(_cfg["cooldown_s"])
            _cfg["cooldown_s"] = cd
    except Exception:
        pass


def get():
    with _lock:
        out = dict(_cfg)
        if isinstance(out.get("cooldown_s"), dict):
            out["cooldown_s"] = dict(out["cooldown_s"])
        return out


def update(patch):
    with _lock:
        for k, v in patch.items():
            if k in DEFAULTS:
                _cfg[k] = v
        try:
            with open(_path, "w", encoding="utf-8") as f:
                json.dump(_cfg, f, indent=2)
        except Exception:
            pass
        out = dict(_cfg)
        if isinstance(out.get("cooldown_s"), dict):
            out["cooldown_s"] = dict(out["cooldown_s"])
        return out
