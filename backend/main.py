import asyncio, os, shutil
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Body, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import config, db, messages, scenarios
from .engine import engine, VIEWS
from .config import ROOT, UPLOAD_DIR


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine.start()
    yield
    engine.running = False


app = FastAPI(title="ClearLine HUD", lifespan=lifespan)
FRONT = os.path.join(ROOT, "frontend")
app.mount("/static", StaticFiles(directory=FRONT), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(FRONT, "index.html"))


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    last = -1
    try:
        while True:
            if engine.seq != last:
                last = engine.seq
                await sock.send_text(engine.state_json)
            await asyncio.sleep(0.04)
    except (WebSocketDisconnect, RuntimeError):
        pass


@app.get("/api/state")
def state():
    s = dict(engine.state)
    s["views"] = {k: {kk: vv for kk, vv in v.items() if kk != "jpeg"} for k, v in s.get("views", {}).items()}
    return s


@app.get("/api/config")
def get_cfg():
    return config.get()


@app.post("/api/config")
def set_cfg(patch: dict = Body(...)):
    was_offline = not bool(config.get().get("network_available", True))
    updated = config.update(patch)
    # Automatically retry queued offline notifications when connectivity returns
    if was_offline and updated.get("network_available", True):
        engine.emergency.retry_queued_notifications(updated)
    return updated


@app.get("/api/languages")
def get_languages():
    return {"languages": messages.languages(), "current": config.get().get("lang", "en")}


@app.get("/api/messages/{lang}")
def get_lang_messages(lang: str):
    return {"lang": lang, "tag": messages.tag(lang), "messages": messages.LANGS.get(lang, messages.LANGS["en"])}


@app.post("/api/source")
def source(body: dict = Body(...)):
    ok, msg = engine.set_source(body.get("view"), body.get("source", ""))
    return JSONResponse({"ok": ok, "message": msg}, status_code=200 if ok else 400)


@app.post("/api/frame/{view}")
async def ingest_frame(view: str, request: Request):
    """Accept live JPEG frame from browser getUserMedia webcam for real AI detection."""
    data = await request.body()
    if not data:
        return JSONResponse({"ok": False, "message": "Empty frame"}, status_code=400)
    ok, msg, res = engine.ingest_browser_frame(view, data)
    if not ok:
        return JSONResponse({"ok": False, "message": msg}, status_code=400)
    # Strip raw event internals for a compact response
    out = dict(res)
    out.pop("events", None)
    return {"ok": True, **out}


@app.post("/api/frame/{view}/clear")
def clear_browser_frame(view: str):
    with engine.lock:
        engine.browser_frames.pop(view, None)
        engine.browser_results.pop(view, None)
    return {"ok": True}


@app.post("/api/detector/reload")
def reload_detector():
    status = engine.reload_detector()
    return {"ok": True, "detector": status}


@app.post("/api/upload/{view}")
async def upload(view: str, file: UploadFile = File(...)):
    if view not in VIEWS + ["driver"]:
        return JSONResponse({"ok": False, "message": "Unknown view"}, status_code=400)
    name = f"{view}_{os.path.basename(file.filename)}"
    path = os.path.join(UPLOAD_DIR, name)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    ok, msg = engine.set_source(view, path)
    return {"ok": ok, "message": msg, "name": name}


@app.get("/api/samples")
def samples():
    d = os.path.join(ROOT, "data", "samples")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


@app.post("/api/gps")
def gps(body: dict = Body(...)):
    engine.sensors.gps.set_real(body["lat"], body["lon"], body.get("speed"), body.get("acc"))
    return {"ok": True}


@app.post("/api/gps/unavailable")
def gps_unavailable(body: dict = Body(...)):
    engine.sensors.gps.set_unavailable(bool(body.get("unavailable", False)))
    return {"ok": True, "unavailable": engine.sensors.gps.force_unavailable}


@app.post("/api/sim/brake")
def sim_brake():
    engine.sensors.imu.trigger_brake()
    return {"ok": True}


@app.post("/api/sim/radar")
def sim_radar(body: dict = Body(...)):
    zone = body.get("zone")
    if zone in VIEWS:
        engine.sensors.radar.trigger(
            zone,
            seconds=float(body.get("seconds", 8.0)),
            obj_type=body.get("obj_type", "vehicle"),
            start_dist=float(body.get("start_dist", 45.0)),
            rel_speed=float(body.get("rel_speed", 5.0)),
        )
    return {"ok": True}


@app.post("/api/sim/crash")
def sim_crash(body: dict = Body(...)):
    ctype = body.get("type", "frontal_impact")
    engine.sensors.imu.trigger_crash(ctype, seconds=float(body.get("seconds", 2.5)))
    return {"ok": True, "simulated": True, "type": ctype}


@app.post("/api/sim/driver")
def sim_driver(body: dict = Body(...)):
    kind = body.get("kind", "distraction")
    engine.driver_monitor.trigger_sim(kind, seconds=float(body.get("seconds", 5.0)))
    return {"ok": True, "simulated": True, "kind": kind}


# ---------- Road Memory & Multi-Vehicle Verification ----------
@app.get("/api/hazards")
def hazards(include_dismissed: bool = False):
    stale_days = float(config.get().get("road_memory_stale_days", 7.0))
    return db.hazards(limit=200, include_dismissed=include_dismissed, stale_days=stale_days)


@app.post("/api/hazards/report")
def report_hazard(body: dict = Body(...)):
    try:
        lat, lon = float(body["lat"]), float(body["lon"])
    except Exception:
        return JSONResponse({"ok": False, "message": "lat and lon required"}, status_code=400)
    row, merged = engine.road_memory.report_external(
        lat=lat, lon=lon,
        typ=body.get("type", "pothole"),
        reporter_id=body.get("reporter_id", "CL-VEH-PEER"),
        conf=float(body.get("confidence", 0.65)),
        severity=body.get("severity", "medium"),
        gps_source=body.get("gps_source", "SIMULATED"),
        origin=body.get("origin", "multi_vehicle_sim"),
        notes=body.get("notes", ""),
    )
    return {"ok": True, "hazard": row, "merged": merged}


@app.post("/api/hazards/multi-vehicle-sim")
def multi_vehicle_sim(body: dict = Body(default={})):
    gps = engine.sensors.gps.read(allow_sim=True) or engine.sensors.gps.last_known
    if not gps:
        return JSONResponse({"ok": False, "message": "No GPS coordinates available"}, status_code=400)
    res = engine.road_memory.simulate_multi_vehicle_verification(
        gps, typ=body.get("type", "pothole"), severity=body.get("severity", "high")
    )
    return {"ok": True, "simulated": True, **res}


@app.patch("/api/hazards/{hid}")
def update_hazard(hid: int, body: dict = Body(...)):
    row = db.update_hazard_status(hid, status=body.get("status"), severity=body.get("severity"), notes=body.get("notes"))
    if not row:
        return JSONResponse({"ok": False, "message": "Hazard not found"}, status_code=404)
    return {"ok": True, "hazard": row}


@app.delete("/api/hazards/{hid}")
def delete_hazard(hid: int):
    ok = db.delete_hazard(hid)
    return JSONResponse({"ok": ok}, status_code=200 if ok else 404)


@app.delete("/api/hazards")
def clear_hazards():
    db.clear_hazards()
    return {"ok": True}


@app.post("/api/hazards/prune-stale")
def prune_stale():
    n = db.prune_stale_hazards(float(config.get().get("road_memory_stale_days", 7.0)))
    return {"ok": True, "pruned": n}


# ---------- Alerts & Scenarios ----------
@app.get("/api/alerts")
def alerts():
    return db.alerts()


@app.get("/api/scenarios")
def list_scenarios():
    return scenarios.SCENARIOS


@app.post("/api/scenarios/{sid}")
def trigger_scenario(sid: str):
    ok, msg = scenarios.run_scenario(sid, engine)
    return JSONResponse({"ok": ok, "message": msg, "simulated": True}, status_code=200 if ok else 400)


# ---------- Emergency Mode, Contacts, Incidents & Notifications ----------
@app.get("/api/emergency")
def emergency_state():
    return engine.emergency.state()


@app.post("/api/emergency/sos")
def emergency_manual_sos():
    """Manual Emergency / SOS activation from the always-visible button."""
    cfg = config.get()
    gps = engine.sensors.gps.read(allow_sim=bool(cfg.get("sim_sensors", True)))
    res = engine.emergency.activate_manual_sos(gps, engine.sensors.gps.last_known, cfg, alert_mgr=engine.alerts)
    return {"ok": True, **res}


@app.post("/api/emergency/end-call")
def emergency_end_call(body: dict = Body(default={})):
    ok, msg, inc = engine.emergency.end_call(
        config.get(), reason=body.get("reason", "Ended by occupant"), alert_mgr=engine.alerts
    )
    return JSONResponse({"ok": ok, "message": msg, "incident": inc}, status_code=200 if ok else 400)


@app.post("/api/emergency/cancel-verify")
def emergency_cancel_verify():
    ok, msg = engine.emergency.cancel_verification(config.get())
    return JSONResponse({"ok": ok, "message": msg}, status_code=200 if ok else 400)


@app.post("/api/emergency/retry-notifications")
def retry_notifications():
    return engine.emergency.retry_queued_notifications(config.get())


@app.get("/api/incidents")
def list_incidents():
    return db.incidents(limit=50)


@app.get("/api/notifications")
def list_notifications(incident_id: str = None):
    return db.notifications(incident_id=incident_id, limit=100)


@app.get("/api/contacts")
def list_contacts():
    return db.contacts()


@app.post("/api/contacts")
def add_contact(body: dict = Body(...)):
    name = str(body.get("name", "")).strip()
    phone = str(body.get("phone", "")).strip()
    if not name or not phone:
        return JSONResponse({"ok": False, "message": "Name and phone number are required"}, status_code=400)
    c = db.add_contact(
        name=name, phone=phone,
        relation=body.get("relation", ""),
        role=body.get("role", "primary"),
        vehicle_reg=body.get("vehicle_reg", ""),
        vehicle_model=body.get("vehicle_model", ""),
        vehicle_color=body.get("vehicle_color", ""),
    )
    return {"ok": True, "contact": c}


@app.delete("/api/contacts/{cid}")
def remove_contact(cid: int):
    ok = db.delete_contact(cid)
    return JSONResponse({"ok": ok}, status_code=200 if ok else 404)


# ---------- V2X Prototype ----------
@app.get("/api/v2x")
def list_v2x():
    return db.v2x_messages(limit=30)


@app.post("/api/v2x/simulate")
def sim_v2x(body: dict = Body(default={})):
    gps = engine.sensors.gps.read(allow_sim=True) or engine.sensors.gps.last_known
    lat = body.get("lat", gps["lat"] if gps else 13.0827)
    lon = body.get("lon", gps["lon"] if gps else 80.2707)
    pkt = engine.v2x.build_packet(
        sender_id=body.get("sender_id", "CL-VEH-V2X-PEER (SIM)"),
        msg_type=body.get("msg_type", "HAZARD_REPORT"),
        lat=lat, lon=lon,
        payload=body.get("payload", {"hazard_type": "road_damaged", "severity": "medium", "conf": 0.7}),
        simulated=True,
    )
    ok, reason, rec = engine.v2x.receive(pkt, road_memory=engine.road_memory)
    return JSONResponse({"ok": ok, "reason": reason, "message": rec}, status_code=200 if ok else 400)
