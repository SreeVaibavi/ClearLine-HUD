"""Realistic Prototype Demonstration Scenarios (Section 13).

Clear labels distinguish LIVE, RECORDED, and SIMULATED inputs.
Never places real 112 calls during testing.
"""
from . import config, fusion

SCENARIOS = [
    {"id": "ped_crossing", "label": "1. Pedestrian crossing ahead", "group": "Collision", "mode": "SIMULATED"},
    {"id": "side_moto", "label": "2. Motorcycle from side", "group": "Collision", "mode": "SIMULATED"},
    {"id": "rear_truck", "label": "3. Vehicle approaching behind", "group": "Collision", "mode": "SIMULATED"},
    {"id": "blind_spot", "label": "4. Vehicle entering blind spot", "group": "Collision", "mode": "SIMULATED"},
    {"id": "pothole", "label": "5. Pothole or damaged road", "group": "Road", "mode": "SIMULATED"},
    {"id": "speed_breaker", "label": "6. Speed breaker ahead", "group": "Road", "mode": "SIMULATED"},
    {"id": "fallen_object", "label": "7. Fallen object on road", "group": "Road", "mode": "SIMULATED"},
    {"id": "hard_brake", "label": "8. Sudden braking event", "group": "Motion", "mode": "SIMULATED"},
    {"id": "low_visibility", "label": "9. Poor visibility adaptation", "group": "Weather", "mode": "SIMULATED"},
    {"id": "predictive_risk", "label": "10. Possible severe collision risk", "group": "Collision", "mode": "SIMULATED"},
    {"id": "severe_crash", "label": "11. Automatic emergency activation", "group": "Emergency", "mode": "SIMULATED"},
    {"id": "manual_sos", "label": "12. Manual SOS activation", "group": "Emergency", "mode": "SIMULATED"},
    {"id": "gps_offline", "label": "13. Toggle GPS unavailable", "group": "Resilience", "mode": "SIMULATED"},
    {"id": "net_offline", "label": "14. Toggle network unavailable", "group": "Resilience", "mode": "SIMULATED"},
    {"id": "uncertain_jolt", "label": "15. Uncertain jolt (10s verify)", "group": "Emergency", "mode": "SIMULATED"},
    {"id": "pothole_bump_reject", "label": "16. False-alarm test (road bump)", "group": "Safety", "mode": "SIMULATED"},
    {"id": "memory_ahead", "label": "17. Stored hazard advance alert", "group": "Road", "mode": "SIMULATED"},
    {"id": "multi_vehicle", "label": "18. Multi-vehicle verification", "group": "Road", "mode": "SIMULATED"},
    {"id": "driver_attention", "label": "19. Driver attention warning", "group": "Driver", "mode": "SIMULATED"},
    {"id": "v2x_alert", "label": "20. Simulated V2X hazard packet", "group": "V2X", "mode": "SIMULATED"},
]


def run_scenario(sid, engine):
    cfg = config.get()
    gps = engine.sensors.gps.read(allow_sim=True) or engine.sensors.gps.last_known
    lat = gps["lat"] if gps else 13.0827
    lon = gps["lon"] if gps else 80.2707

    if sid == "rear_truck":
        engine.sensors.radar.trigger("rear", seconds=7.0, obj_type="truck", start_dist=32.0, rel_speed=11.0)
        return True, "SIMULATED: Fast truck approaching from behind (radar trigger)."

    if sid == "ped_crossing":
        ev = fusion.ev("ped_risk", "front", 4, 3, 0.89, "person", src="SIM-SCENARIO",
                       stage="HIGH_PRIORITY_WARNING", collision_prob=0.84,
                       reason="SIMULATED: Pedestrian crossing into vehicle path")
        engine.inject_scenario_event(ev, ttl=5.0)
        return True, "SIMULATED: Pedestrian crossing warning triggered."

    if sid == "side_moto":
        ev = fusion.ev("two_left", "left", 3, 2, 0.86, "motorcycle", src="SIM-SCENARIO",
                       stage="COLLISION_RISK_PREDICTED", collision_prob=0.62,
                       reason="SIMULATED: Motorcycle approaching from left side")
        engine.inject_scenario_event(ev, ttl=5.0)
        return True, "SIMULATED: Motorcycle approaching from left."

    if sid == "blind_spot":
        engine.sensors.radar.trigger("right", seconds=7.0, obj_type="car", start_dist=10.0, rel_speed=2.0)
        ev = fusion.ev("blind_right", "right", 3, 2, 0.90, "car", src="SIM-SCENARIO",
                       stage="POTENTIAL_HAZARD", reason="SIMULATED: Vehicle occupying right blind spot")
        engine.inject_scenario_event(ev, ttl=5.0)
        return True, "SIMULATED: Vehicle in right blind spot."

    if sid == "pothole":
        row, _ = engine.road_memory.report_external(
            lat, lon, "pothole", reporter_id=cfg.get("vehicle_id", "CL-VEH-001"),
            conf=0.72, severity="high", gps_source="SIMULATED", origin="scenario_sim",
            notes="SIMULATED pothole scenario"
        )
        ev = fusion.ev("pothole", "front", 3, 2, 0.72, "pothole", src="SIM-SCENARIO",
                       stage="POTENTIAL_HAZARD", reason="SIMULATED: Pothole recorded to Road Memory")
        engine.inject_scenario_event(ev, ttl=5.0)
        return True, f"SIMULATED: Pothole recorded (id={row['id']}, status={row['status']})."

    if sid == "speed_breaker":
        row, _ = engine.road_memory.report_external(
            lat, lon, "speed_breaker", reporter_id=cfg.get("vehicle_id", "CL-VEH-001"),
            conf=0.70, severity="medium", gps_source="SIMULATED", origin="scenario_sim",
            notes="SIMULATED speed breaker"
        )
        ev = fusion.ev("speed_breaker", "front", 2, 1, 0.70, "speed_breaker", src="SIM-SCENARIO",
                       stage="POTENTIAL_HAZARD", reason="SIMULATED: Speed breaker ahead — reduce speed")
        engine.inject_scenario_event(ev, ttl=5.0)
        return True, "SIMULATED: Speed breaker warning triggered."

    if sid == "fallen_object":
        ev = fusion.ev("fallen_object", "front", 4, 3, 0.85, "debris", src="SIM-SCENARIO",
                       stage="HIGH_PRIORITY_WARNING", collision_prob=0.76,
                       reason="SIMULATED: Fallen object / debris obstructing lane ahead")
        engine.inject_scenario_event(ev, ttl=5.0)
        return True, "SIMULATED: Fallen object obstruction alert triggered."

    if sid == "hard_brake":
        engine.sensors.imu.trigger_brake(seconds=2.5)
        return True, "SIMULATED: Sudden hard braking event triggered (must NOT trigger crash emergency)."

    if sid == "memory_ahead":
        engine.road_memory.report_external(
            lat + 0.00025, lon + 0.0001, "road_damaged", reporter_id="CL-VEH-PEER-1",
            conf=0.75, severity="high", gps_source="SIMULATED", origin="scenario_sim"
        )
        engine.road_memory.report_external(
            lat + 0.00026, lon + 0.00011, "road_damaged", reporter_id="CL-VEH-PEER-2",
            conf=0.80, severity="high", gps_source="SIMULATED", origin="scenario_sim"
        )
        engine.road_memory.last_approach.clear()
        return True, "SIMULATED: Verified road hazard placed ~30m ahead — advance warning active."

    if sid == "low_visibility":
        ev = fusion.ev("vis_unreliable", "all", 2, 2, 0.85, "visibility", src="SIM-SCENARIO",
                       reason="SIMULATED: Heavy fog/rain visibility drop — wider warning margins active")
        engine.inject_scenario_event(ev, ttl=6.0)
        return True, "SIMULATED: Poor visibility warning triggered."

    if sid == "driver_attention":
        engine.driver_monitor.trigger_sim("eye_closure", seconds=5.5)
        return True, "SIMULATED: Driver eye-closure indicator (non-medical) active for 5.5s."

    if sid == "multi_vehicle":
        res = engine.road_memory.simulate_multi_vehicle_verification(gps or {"lat": lat, "lon": lon}, typ="pothole", severity="high")
        return True, f"SIMULATED: Vehicle A + B independently verified hazard (status={res['vehicle_b']['status']}, conf={res['vehicle_b']['confidence']})."

    if sid == "predictive_risk":
        ev = fusion.ev("collision_predicted", "front", 3, 2, 0.81, "vehicle", src="SIM-SCENARIO",
                       stage="COLLISION_RISK_PREDICTED", collision_prob=0.69,
                       reason="SIMULATED: Closing trajectory predicts collision risk ahead")
        engine.inject_scenario_event(ev, ttl=5.0)
        return True, "SIMULATED: Predictive collision warning triggered before impact."

    if sid == "severe_crash":
        engine.sensors.imu.trigger_crash("rear_impact", seconds=2.5)
        return True, "SIMULATED: Severe rear impact triggered — Automatic Emergency Mode activates immediately (TEST MODE)."

    if sid == "manual_sos":
        res = engine.emergency.activate_manual_sos(
            engine.sensors.gps.read(allow_sim=bool(cfg.get("sim_sensors", True))),
            engine.sensors.gps.last_known, cfg, alert_mgr=engine.alerts
        )
        return True, f"MANUAL SOS activated (incident {res['incident']['id']}, TEST MODE — no real 112 call)."

    if sid == "uncertain_jolt":
        engine.sensors.imu.trigger_crash("uncertain_jolt", seconds=2.0)
        return True, "SIMULATED: Uncertain jolt triggered — 10s verification countdown (auto-escalates if unresponsive)."

    if sid == "pothole_bump_reject":
        engine.sensors.imu.trigger_crash("pothole_bump", seconds=1.5)
        return True, "SIMULATED: Sharp vertical road bump — crash detector should REJECT it as a false alarm."

    if sid == "gps_offline":
        new_state = not engine.sensors.gps.force_unavailable
        engine.sensors.gps.set_unavailable(new_state)
        return True, f"GPS forced UNAVAILABLE = {new_state} (Emergency Mode falls back to last known location)."

    if sid == "net_offline":
        cur = bool(cfg.get("network_available", True))
        config.update({"network_available": not cur})
        if cur:
            return True, "Network set OFFLINE — emergency notifications will queue locally."
        res = engine.emergency.retry_queued_notifications(config.get())
        return True, f"Network restored — retried {res['retried']} queued notification(s)."

    if sid == "v2x_alert":
        pkt = engine.v2x.build_packet(
            sender_id="CL-VEH-V2X-7 (SIM)",
            msg_type="OBSTRUCTION",
            lat=lat + 0.0004,
            lon=lon + 0.0002,
            payload={"hazard_type": "debris", "severity": "high", "conf": 0.78},
            simulated=True,
        )
        ok, reason, _ = engine.v2x.receive(pkt, road_memory=engine.road_memory)
        ev = fusion.ev("v2x_hazard", "front", 3, 2, 0.78, "debris", src="SIM-V2X",
                       stage="POTENTIAL_HAZARD", reason=f"SIMULATED V2X packet ({reason}) from CL-VEH-V2X-7")
        engine.inject_scenario_event(ev, ttl=5.0)
        return ok, f"SIMULATED V2X OBSTRUCTION packet: {reason}."

    return False, f"Unknown scenario: {sid}"
