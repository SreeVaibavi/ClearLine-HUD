import os, sys, tempfile
os.environ["CLEARLINE_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from collections import deque
from backend import fusion, weather, config
from backend.alerts import AlertManager
from backend.road_hazards import signal_color, transitions
from backend.tracker import Tracker


def det(b, label="car", group="vehicle", conf=0.9):
    return {"label": label, "group": group, "conf": conf, "bbox": list(b)}


def test_tracker_keeps_id():
    tr = Tracker()
    a = tr.update([det((100, 100, 200, 200))], 0.0)[0]["track"].id
    b = tr.update([det((105, 102, 207, 205))], 0.1)[0]["track"].id
    assert a == b


def test_closing_speed_and_ttc():
    hist = deque((t * 0.1, 30 - 10 * t * 0.1) for t in range(15))
    cl = fusion.closing_speed(hist)
    assert abs(cl - 10) < 0.5


def test_front_collision_red():
    o = {"group": "vehicle", "dist": 10, "ttc": 1.5, "closing": 6, "very_close": False, "bbox": [200, 200, 400, 400]}
    code, pri, lvl = fusion.assess(o, "front", 0.28, 0.72, 0.5, 0.1, 480)
    assert (code, pri, lvl) == ("front_collision", 4, 3)


def test_detection_alone_is_not_collision():
    o = {"group": "vehicle", "dist": 40, "ttc": None, "closing": 0.0, "very_close": False, "bbox": [300, 200, 340, 240]}
    assert fusion.assess(o, "front", 0.28, 0.72, 0.5, 0.01, 480) is None


def test_vehicle_outside_corridor_ignored_in_front():
    o = {"group": "vehicle", "dist": 4, "ttc": 1.0, "closing": 5, "very_close": False, "bbox": [0, 200, 60, 260]}
    assert fusion.assess(o, "front", 0.28, 0.72, 0.05, 0.02, 480) is None


def test_alert_cooldown_and_escalation():
    cfg = config.get()
    am = AlertManager()
    e = fusion.ev("pothole", "front", 2, 2, 0.8)
    assert len(am.process([e], 0, cfg)) == 1
    assert am.process([e], 0, cfg) == []
    hi = fusion.ev("pothole", "front", 4, 3, 0.8)
    import time; time.sleep(1.05)
    assert len(am.process([hi], 0, cfg)) == 1


def test_weather_low_light_and_fog():
    dark = np.full((240, 320, 3), 15, np.uint8)
    w = weather.analyze(dark)
    assert "LOW LIGHT" in w["conditions"] and w["visibility"] < 60
    fog = np.full((240, 320, 3), 175, np.uint8) + np.random.randint(0, 6, (240, 320, 3), dtype=np.uint8)
    assert "FOG / HAZE" in weather.analyze(fog)["conditions"]
    clear = np.random.randint(0, 255, (240, 320, 3), dtype=np.uint8)
    assert weather.analyze(clear)["visibility"] >= 60


def test_signal_color():
    red = np.zeros((20, 10, 3), np.uint8); red[2:8, 2:8] = (0, 0, 255)
    green = np.zeros((20, 10, 3), np.uint8); green[12:18, 2:8] = (0, 255, 0)
    assert signal_color(red) == "red" and signal_color(green) == "green"
    assert signal_color(np.zeros((20, 10, 3), np.uint8)) == "unknown"


def test_band_transitions():
    sig = np.array([1, 0, 1, 0, 1, 0, 1, 0], dtype=np.float32)
    assert transitions(sig, 0.5) >= 6
    assert transitions(np.ones(8, np.float32), 0.5) == 0
