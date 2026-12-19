import os, sys, tempfile, time
os.environ["CLEARLINE_DB"] = os.path.join(tempfile.mkdtemp(), "upgraded_test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from collections import deque
from fastapi.testclient import TestClient

from backend import config, db, fusion, messages, predictive, weather
from backend.accident import AccidentDetector
from backend.alerts import AlertManager
from backend.driver_monitor import DriverMonitor
from backend.emergency import EmergencyManager
from backend.road_memory import RoadMemory
from backend.sensors import SimGPS, SimIMU
from backend.tracker import Tracker
from backend.v2x import V2XBus


def test_all_ten_languages_present_and_complete():
    expected = {"en", "hi", "ta", "te", "kn", "ml", "bn", "mr", "gu", "pa"}
    assert set(messages.LANGS.keys()) == expected
    en_keys = set(messages.LANGS["en"].keys())
    for lang in expected:
        d = messages.LANGS[lang]
        assert set(d.keys()) == en_keys, f"Missing keys in {lang}"
        for k, v in d.items():
            assert isinstance(v, str) and len(v.strip()) > 0
        if lang != "en":
            # Verify actual native-script translations, not copied English
            assert d["rear_truck_fast"] != messages.LANGS["en"]["rear_truck_fast"]
            assert d["accident_detected"] != messages.LANGS["en"]["accident_detected"]
            assert d["emergency_call_initiated"] != messages.LANGS["en"]["emergency_call_initiated"]


def test_predictive_insufficient_data_does_not_fabricate_prob():
    tr = Tracker()
    det = {"label": "car", "group": "vehicle", "conf": 0.9, "bbox": [250, 200, 350, 280]}
    tr.update([det], 0.0)
    track = det["track"]
    obj = {"bbox": track.bbox, "dist": None, "closing": None, "ttc": None, "group": "vehicle", "label": "car"}
    res = predictive.evaluate_object(obj, track, "front", 0.28, 0.72, 640, 480)
    assert res["data_sufficient"] is False
    assert res["collision_prob"] is None
    assert res["stage"] == predictive.STAGE_DETECTED


def test_predictive_pedestrian_crossing_cutin():
    tr = Tracker()
    for i in range(6):
        x = 30 + i * 16  # moving right toward corridor (0.28..0.72), still approaching edge
        det = {"label": "person", "group": "pedestrian", "conf": 0.9, "bbox": [x, 220, x + 36, 330]}
        tr.update([det], i * 0.15)
    track = det["track"]
    obj = {"bbox": track.bbox, "dist": 14.0, "closing": 1.0, "ttc": None, "group": "pedestrian", "label": "person"}
    res = predictive.evaluate_object(obj, track, "front", 0.28, 0.72, 640, 480)
    assert res["moving_into_path"] is True
    assert res["stage"] == predictive.STAGE_PREDICTED
    assert res["pred_code"] == "ped_crossing_intent"
    assert res["collision_prob"] is not None and 0 < res["collision_prob"] <= 1


def test_road_memory_dedup_and_multi_vehicle_verification():
    rm = RoadMemory()
    db.clear_hazards()
    r1, m1 = rm.report_external(13.0827, 80.2707, "pothole", "VEH-A", conf=0.55, severity="medium")
    assert m1 is False and r1["status"] == "unverified" and r1["obs_count"] == 1
    # Same vehicle reports again -> still unverified (obs=2)
    r2, m2 = rm.report_external(13.08272, 80.27071, "pothole", "VEH-A", conf=0.55, severity="medium")
    assert m2 is True and r2["id"] == r1["id"] and r2["obs_count"] == 2 and r2["unique_vehicles"] == 1
    # Independent Vehicle B reports nearby -> VERIFIED with higher confidence!
    r3, m3 = rm.report_external(13.08274, 80.27072, "pothole", "VEH-B", conf=0.62, severity="high")
    assert m3 is True and r3["id"] == r1["id"] and r3["status"] == "verified"
    assert r3["unique_vehicles"] == 2 and r3["confidence"] > r1["confidence"]
    assert r3["severity"] == "high"
    # Approach warning triggered when vehicle is nearby
    nearby, evs = rm.approach_events({"lat": 13.0828, "lon": 80.2708}, config.get())
    assert len(nearby) >= 1 and len(evs) >= 1 and evs[0]["code"] == "road_memory_ahead"


def test_road_memory_update_and_delete():
    row, _ = db.upsert_hazard(13.0900, 80.2800, "SIMULATED", "crack", 0.3, "front", "heuristic", reporter_id="VEH-X")
    upd = db.update_hazard_status(row["id"], status="dismissed", notes="false positive")
    assert upd["status"] == "dismissed"
    assert db.delete_hazard(row["id"]) is True


def test_v2x_validation_and_tamper_rejection():
    bus = V2XBus()
    rm = RoadMemory()
    pkt = bus.build_packet("VEH-PEER-1", "OBSTRUCTION", 13.085, 80.275, {"hazard_type": "debris", "severity": "high"})
    ok, reason, rec = bus.receive(pkt, road_memory=rm)
    assert ok is True and reason == "accepted" and rec["signature_valid"] is True
    # Duplicate rejected
    ok2, reason2, _ = bus.receive(pkt)
    assert ok2 is False and reason2 == "duplicate_msg_id"
    # Tampered signature rejected
    bad = bus.build_packet("VEH-PEER-2", "HAZARD_REPORT", 13.085, 80.275, {"hazard_type": "pothole"})
    bad["lat"] = 14.0
    ok3, reason3, _ = bus.receive(bad)
    assert ok3 is False and reason3 == "bad_signature"
    # Expired timestamp rejected
    old = bus.build_packet("VEH-PEER-3", "HAZARD_REPORT", 13.085, 80.275)
    old["ts"] = time.time() - 300
    ok4, reason4, _ = bus.receive(old)
    assert ok4 is False and reason4 == "expired_timestamp"


def test_driver_monitor_non_medical_sim():
    dm = DriverMonitor()
    idle = dm.analyze(None)
    assert idle["status"] == "OFF" and "Non-medical" in idle["disclaimer"]
    dm.trigger_sim("eye_closure", seconds=2.0)
    st = dm.analyze(None)
    assert st["simulated"] is True and st["indicator"] == "driver_drowsy" and st["status"] == "WARNING"


def test_accident_detector_rejects_false_alarms_and_detects_severe_crash():
    ad = AccidentDetector()
    # Normal hard brake alone -> NOT a crash
    brake_imu = {"ax": -5.5, "ay": 0.1, "az": 9.81, "gx": 0.5, "gy": 0.5, "gz": 0.5, "pitch_deg": 1.0, "roll_deg": 0.5, "total_g": 1.15, "jerk_ms3": -10.0, "source": "SIMULATED"}
    assert ad.assess(brake_imu) is None
    # Pothole vertical bump -> explicitly rejected
    bump_imu = {"ax": -1.2, "ay": 0.8, "az": 19.8, "gx": 2.0, "gy": 8.0, "gz": 1.0, "pitch_deg": 2.0, "roll_deg": 1.0, "total_g": 2.03, "jerk_ms3": 12.0, "source": "SIMULATED"}
    bump = ad.assess(bump_imu)
    assert bump is not None and bump["triggered"] is False and bump["tier"] == "rejected_road_bump"
    # Severe rear impact -> IMMEDIATE emergency mode
    rear_imu = {"ax": 26.5, "ay": -2.0, "az": 10.8, "gx": 5.0, "gy": -32.0, "gz": 4.0, "pitch_deg": 12.0, "roll_deg": 2.0, "total_g": 2.93, "jerk_ms3": 85.0, "source": "SIMULATED"}
    det = ad.assess(rear_imu)
    assert det is not None and det["triggered"] is True and det["tier"] == "immediate" and det["accident_type"] == "rear_impact"
    # Rollover -> IMMEDIATE emergency mode
    ad2 = AccidentDetector()
    roll_imu = {"ax": -14.0, "ay": 18.0, "az": -6.5, "gx": 115.0, "gy": 40.0, "gz": 20.0, "pitch_deg": 18.0, "roll_deg": 108.0, "total_g": 2.4, "jerk_ms3": 45.0, "source": "SIMULATED"}
    det2 = ad2.assess(roll_imu)
    assert det2 is not None and det2["triggered"] is True and det2["tier"] == "immediate" and det2["accident_type"] == "rollover"


def test_emergency_workflow_end_call_and_offline_queue():
    cfg = config.get()
    cfg["network_available"] = False
    cfg["emergency_webhook_url"] = ""
    c = db.add_contact("Test Family", "+919876543210", relation="Sibling", role="primary", vehicle_reg="TN01AB1234", vehicle_model="Hatchback")
    em = EmergencyManager()
    am = AlertManager()
    det = {"triggered": True, "tier": "immediate", "accident_type": "rear_impact", "severity": "SEVERE", "confidence": 0.91, "signals": {"total_g": 2.9}, "reasons": ["extreme_g"], "simulated": True}
    gps = {"lat": 13.0827, "lon": 80.2707, "acc": 8.0, "status": "SIMULATED", "simulated": True}

    res = em.handle_detection(det, gps, gps, cfg, alert_mgr=am)
    assert res["event"] == "emergency_activated"
    assert em.mode == "EMERGENCY"
    inc = res["incident"]
    assert inc["call_status"] == "TEST_MODE_CALL_INITIATED"
    assert inc["map_link"] and "13.082700,80.270700" in inc["map_link"]
    # Offline notification must be queued (not falsely marked delivered!)
    notifs = db.notifications(incident_id=inc["id"])
    assert any(n["status"] == "queued" for n in notifs)

    # Restore network and retry queued
    cfg["network_available"] = True
    r = em.retry_queued_notifications(cfg)
    assert r["retried"] >= 1

    # Duplicate notification prevention
    dup_rec, is_dup = db.log_notification(inc["id"], c["id"], c["name"], c["phone"], "simulated_test", "simulated_sent", "dup")
    assert is_dup is True

    # Manual END CALL preserves incident & GPS and exits emergency mode without redial
    ok, msg, saved = em.end_call(cfg, reason="Occupant safe", alert_mgr=am)
    assert ok is True and em.mode == "NORMAL" and saved["call_status"] == "ENDED_BY_USER"
    assert saved["lat"] == 13.0827 and saved["lon"] == 80.2707

    # Uncertain verification window auto-escalates when unresponsive
    cfg2 = {**cfg, "emergency_verify_window_s": 0.1}
    u_det = {**det, "tier": "verify", "severity": "HIGH", "confidence": 0.58}
    em.last_ended_ts = 0.0
    v = em.handle_detection(u_det, None, gps, cfg2, alert_mgr=am)
    assert v["event"] == "verifying" and em.mode == "VERIFYING"
    time.sleep(0.15)
    esc = em.tick(None, gps, cfg2, alert_mgr=am)
    assert esc is not None and esc["event"] == "emergency_activated"
    assert esc["incident"]["gps_status"] == "LAST_KNOWN"


def test_weather_adaptation_night_and_glare():
    night = np.full((240, 320, 3), 12, np.uint8)
    w = weather.analyze(night)
    assert w["night"] is True and w["adaptation"]["ttc_margin_mult"] >= 1.2
    assert "advisory" in w["adaptation"]


def test_fastapi_endpoints_smoke():
    from backend.main import app
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        langs = client.get("/api/languages").json()
        assert len(langs["languages"]) == 10
        ta = client.get("/api/messages/ta").json()
        assert ta["tag"] == "ta-IN" and "லாரி" in ta["messages"]["rear_truck_fast"]
        sc = client.get("/api/scenarios").json()
        assert len(sc) >= 15
        assert client.post("/api/hazards/multi-vehicle-sim", json={"type": "pothole"}).json()["ok"] is True
        assert client.post("/api/v2x/simulate").json()["ok"] is True
        c = client.post("/api/contacts", json={"name": "API Contact", "phone": "+919999999999"}).json()
        assert c["ok"] is True
        assert client.delete(f"/api/contacts/{c['contact']['id']}").json()["ok"] is True
        assert client.post("/api/scenarios/pothole_bump_reject").json()["ok"] is True
        # Test Manual SOS activation + END CALL workflow
        sos = client.post("/api/emergency/sos").json()
        assert sos["ok"] is True and sos["incident"]["activation_mode"] == "MANUAL_SOS"
        assert sos["incident"]["headline"] == "MANUAL SOS ACTIVATED"
        end = client.post("/api/emergency/end-call", json={"reason": "test"}).json()
        assert end["ok"] is True and end["incident"]["call_status"] == "ENDED_BY_USER"
        # Test browser webcam JPEG ingestion endpoint
        sample_img = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "samples", "bus.jpg")
        with open(sample_img, "rb") as f:
            r = client.post("/api/frame/front", content=f.read(), headers={"Content-Type": "image/jpeg"})
        assert r.status_code == 200 and r.json()["ok"] is True
        client.post("/api/frame/front/clear")
