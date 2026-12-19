import sqlite3, threading, time, os, json, math
from .config import DATA_DIR

_lock = threading.Lock()
_db_path = os.environ.get("CLEARLINE_DB") or os.path.join(DATA_DIR, "clearline.db")
os.makedirs(os.path.dirname(_db_path) or ".", exist_ok=True)
_con = sqlite3.connect(_db_path, check_same_thread=False)
_con.row_factory = sqlite3.Row


def _init():
    _con.executescript("""
    CREATE TABLE IF NOT EXISTS hazards(
        id INTEGER PRIMARY KEY,
        ts REAL,
        lat REAL,
        lon REAL,
        gps_source TEXT,
        type TEXT,
        confidence REAL,
        view TEXT,
        origin TEXT,
        severity TEXT DEFAULT 'medium',
        first_ts REAL,
        last_ts REAL,
        obs_count INTEGER DEFAULT 1,
        reporter_ids TEXT DEFAULT '[]',
        status TEXT DEFAULT 'unverified',
        notes TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS alerts(
        id INTEGER PRIMARY KEY,
        ts REAL,
        code TEXT,
        zone TEXT,
        priority INTEGER,
        level INTEGER,
        text TEXT,
        latency_ms REAL,
        lang TEXT DEFAULT 'en-IN'
    );
    CREATE TABLE IF NOT EXISTS incidents(
        id TEXT PRIMARY KEY,
        ts REAL,
        lat REAL,
        lon REAL,
        gps_status TEXT,
        gps_acc REAL,
        gps_live INTEGER DEFAULT 0,
        map_link TEXT,
        accident_type TEXT,
        severity TEXT,
        confidence REAL,
        signals_json TEXT,
        status TEXT,
        call_status TEXT,
        call_number TEXT,
        call_ended_ts REAL,
        call_end_reason TEXT,
        cancelled_by_user INTEGER DEFAULT 0,
        vehicle_id TEXT,
        simulated INTEGER DEFAULT 0,
        notes TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS emergency_contacts(
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        relation TEXT DEFAULT '',
        role TEXT DEFAULT 'primary',
        vehicle_reg TEXT DEFAULT '',
        vehicle_model TEXT DEFAULT '',
        vehicle_color TEXT DEFAULT '',
        created_at REAL
    );
    CREATE TABLE IF NOT EXISTS notifications(
        id INTEGER PRIMARY KEY,
        incident_id TEXT,
        contact_id INTEGER,
        contact_name TEXT,
        phone TEXT,
        channel TEXT,
        status TEXT,
        message TEXT,
        attempts INTEGER DEFAULT 1,
        last_error TEXT DEFAULT '',
        ts REAL
    );
    CREATE TABLE IF NOT EXISTS v2x_messages(
        id INTEGER PRIMARY KEY,
        msg_id TEXT UNIQUE,
        sender_id TEXT,
        msg_type TEXT,
        lat REAL,
        lon REAL,
        ts REAL,
        payload_json TEXT,
        signature_valid INTEGER DEFAULT 1,
        simulated INTEGER DEFAULT 1
    );
    """)
    # Migrate existing older hazards/alerts tables safely
    hz_cols = {r["name"] for r in _con.execute("PRAGMA table_info(hazards)").fetchall()}
    for col, ddl in [
        ("severity", "TEXT DEFAULT 'medium'"),
        ("first_ts", "REAL"),
        ("last_ts", "REAL"),
        ("obs_count", "INTEGER DEFAULT 1"),
        ("reporter_ids", "TEXT DEFAULT '[]'"),
        ("status", "TEXT DEFAULT 'unverified'"),
        ("notes", "TEXT DEFAULT ''"),
    ]:
        if col not in hz_cols:
            _con.execute(f"ALTER TABLE hazards ADD COLUMN {col} {ddl}")
    al_cols = {r["name"] for r in _con.execute("PRAGMA table_info(alerts)").fetchall()}
    if "lang" not in al_cols:
        _con.execute("ALTER TABLE alerts ADD COLUMN lang TEXT DEFAULT 'en-IN'")
    _con.commit()


_init()


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def _hazard_row(r):
    d = dict(r)
    try:
        d["reporter_ids"] = json.loads(d.get("reporter_ids") or "[]")
    except Exception:
        d["reporter_ids"] = []
    d["unique_vehicles"] = len(d["reporter_ids"])
    d["first_ts"] = d.get("first_ts") or d.get("ts")
    d["last_ts"] = d.get("last_ts") or d.get("ts")
    d["obs_count"] = d.get("obs_count") or 1
    d["status"] = d.get("status") or "unverified"
    d["severity"] = d.get("severity") or "medium"
    return d


def upsert_hazard(lat, lon, gps_source, typ, conf, view, origin,
                  severity="medium", reporter_id="CL-VEH-001", merge_m=25.0, notes=""):
    """Insert a hazard or merge into an existing nearby hazard of the same type."""
    now = time.time()
    with _lock:
        rows = _con.execute(
            "SELECT * FROM hazards WHERE type=? AND status != 'dismissed'", (typ,)
        ).fetchall()
        match = None
        best_d = merge_m + 1.0
        for r in rows:
            d = haversine_m(lat, lon, r["lat"], r["lon"])
            if d <= merge_m and d < best_d:
                best_d = d
                match = r
        if match is not None:
            reporters = []
            try:
                reporters = json.loads(match["reporter_ids"] or "[]")
            except Exception:
                reporters = []
            is_new_vehicle = reporter_id and reporter_id not in reporters
            if is_new_vehicle:
                reporters.append(reporter_id)
            obs = int(match["obs_count"] or 1) + 1
            # Running weighted average for location
            nlat = (match["lat"] * (obs - 1) + lat) / obs
            nlon = (match["lon"] * (obs - 1) + lon) / obs
            # Confidence grows modestly with repeated & especially independent vehicle reports
            base_c = max(float(match["confidence"] or 0.3), float(conf or 0.3))
            boost = 0.08 * (len(reporters) - 1) + min(0.10, 0.02 * (obs - 1))
            new_conf = round(min(0.98, base_c + boost), 3)
            # Determine verification status
            if match["status"] == "verified" or len(reporters) >= 2:
                status = "verified"
            elif obs >= 3:
                status = "repeated"
            else:
                status = "unverified"
            # Preserve higher severity
            sev_rank = {"low": 1, "medium": 2, "high": 3, "critical": 4}
            new_sev = severity if sev_rank.get(severity, 2) >= sev_rank.get(match["severity"] or "medium", 2) else match["severity"]
            # If real GPS arrives for a previously simulated point, upgrade source
            new_gps_src = gps_source if gps_source != "SIMULATED" else match["gps_source"]
            _con.execute("""
                UPDATE hazards
                SET ts=?, last_ts=?, lat=?, lon=?, gps_source=?, confidence=?,
                    severity=?, obs_count=?, reporter_ids=?, status=?, notes=?
                WHERE id=?
            """, (now, now, nlat, nlon, new_gps_src, new_conf, new_sev, obs,
                  json.dumps(reporters), status, notes or match["notes"] or "", match["id"]))
            _con.commit()
            updated = _con.execute("SELECT * FROM hazards WHERE id=?", (match["id"],)).fetchone()
            return _hazard_row(updated), True
        reporters = [reporter_id] if reporter_id else []
        cur = _con.execute("""
            INSERT INTO hazards(ts,first_ts,last_ts,lat,lon,gps_source,type,confidence,view,origin,severity,obs_count,reporter_ids,status,notes)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (now, now, now, lat, lon, gps_source, typ, round(float(conf), 3), view, origin,
              severity, 1, json.dumps(reporters), "unverified", notes))
        _con.commit()
        row = _con.execute("SELECT * FROM hazards WHERE id=?", (cur.lastrowid,)).fetchone()
        return _hazard_row(row), False


def add_hazard(lat, lon, gps_source, typ, conf, view, origin, severity="medium", reporter_id="CL-VEH-001"):
    """Backward-compatible wrapper that also deduplicates via upsert_hazard."""
    row, _ = upsert_hazard(lat, lon, gps_source, typ, conf, view, origin,
                           severity=severity, reporter_id=reporter_id)
    return row


def update_hazard_status(hid, status=None, severity=None, notes=None):
    allowed = {"unverified", "repeated", "verified", "dismissed"}
    with _lock:
        r = _con.execute("SELECT * FROM hazards WHERE id=?", (hid,)).fetchone()
        if not r:
            return None
        new_status = status if status in allowed else r["status"]
        new_sev = severity if severity in {"low", "medium", "high", "critical"} else r["severity"]
        new_notes = notes if notes is not None else r["notes"]
        _con.execute("UPDATE hazards SET status=?, severity=?, notes=?, last_ts=? WHERE id=?",
                     (new_status, new_sev, new_notes, time.time(), hid))
        _con.commit()
        return _hazard_row(_con.execute("SELECT * FROM hazards WHERE id=?", (hid,)).fetchone())


def delete_hazard(hid):
    with _lock:
        cur = _con.execute("DELETE FROM hazards WHERE id=?", (hid,))
        _con.commit()
        return cur.rowcount > 0


def hazards(limit=200, include_dismissed=False, stale_days=7.0):
    now = time.time()
    stale_s = stale_days * 86400.0
    with _lock:
        if include_dismissed:
            rows = _con.execute("SELECT * FROM hazards ORDER BY last_ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = _con.execute("SELECT * FROM hazards WHERE status != 'dismissed' ORDER BY last_ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = _hazard_row(r)
        d["stale"] = (now - float(d["last_ts"])) > stale_s
        out.append(d)
    return out


def prune_stale_hazards(stale_days=7.0):
    cutoff = time.time() - stale_days * 86400.0
    with _lock:
        cur = _con.execute("UPDATE hazards SET status='dismissed' WHERE last_ts < ? AND status != 'verified'", (cutoff,))
        _con.commit()
        return cur.rowcount


def clear_hazards():
    with _lock:
        _con.execute("DELETE FROM hazards")
        _con.commit()


def add_alert(a):
    with _lock:
        _con.execute("INSERT INTO alerts(ts,code,zone,priority,level,text,latency_ms,lang) VALUES(?,?,?,?,?,?,?,?)",
                     (a["ts"], a["code"], a["zone"], a["priority"], a["level"], a["text"],
                      a.get("latency_ms"), a.get("lang", "en-IN")))
        _con.commit()


def alerts(limit=100):
    with _lock:
        return [dict(r) for r in _con.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,))]


# ---------- incidents ----------
def save_incident(inc):
    with _lock:
        _con.execute("""
            INSERT OR REPLACE INTO incidents(
                id, ts, lat, lon, gps_status, gps_acc, gps_live, map_link,
                accident_type, severity, confidence, signals_json, status,
                call_status, call_number, call_ended_ts, call_end_reason,
                cancelled_by_user, vehicle_id, simulated, notes
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            inc["id"], inc["ts"], inc.get("lat"), inc.get("lon"),
            inc.get("gps_status", "UNAVAILABLE"), inc.get("gps_acc"),
            1 if inc.get("gps_live") else 0, inc.get("map_link"),
            inc.get("accident_type", "possible_collision"), inc.get("severity", "SEVERE"),
            inc.get("confidence", 0.0), json.dumps(inc.get("signals", {})),
            inc.get("status", "active"), inc.get("call_status", ""),
            inc.get("call_number", "112"), inc.get("call_ended_ts"),
            inc.get("call_end_reason", ""), 1 if inc.get("cancelled_by_user") else 0,
            inc.get("vehicle_id", ""), 1 if inc.get("simulated") else 0, inc.get("notes", ""),
        ))
        _con.commit()


def incidents(limit=50):
    with _lock:
        rows = _con.execute("SELECT * FROM incidents ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["signals"] = json.loads(d.pop("signals_json") or "{}")
        except Exception:
            d["signals"] = {}
        d["gps_live"] = bool(d.get("gps_live"))
        d["cancelled_by_user"] = bool(d.get("cancelled_by_user"))
        d["simulated"] = bool(d.get("simulated"))
        out.append(d)
    return out


# ---------- emergency contacts ----------
def add_contact(name, phone, relation="", role="primary", vehicle_reg="", vehicle_model="", vehicle_color=""):
    with _lock:
        cur = _con.execute("""
            INSERT INTO emergency_contacts(name, phone, relation, role, vehicle_reg, vehicle_model, vehicle_color, created_at)
            VALUES(?,?,?,?,?,?,?,?)
        """, (name.strip(), phone.strip(), relation.strip(), role, vehicle_reg.strip(),
              vehicle_model.strip(), vehicle_color.strip(), time.time()))
        _con.commit()
        return dict(_con.execute("SELECT * FROM emergency_contacts WHERE id=?", (cur.lastrowid,)).fetchone())


def contacts():
    with _lock:
        return [dict(r) for r in _con.execute("SELECT * FROM emergency_contacts ORDER BY role ASC, id ASC").fetchall()]


def delete_contact(cid):
    with _lock:
        cur = _con.execute("DELETE FROM emergency_contacts WHERE id=?", (cid,))
        _con.commit()
        return cur.rowcount > 0


# ---------- notifications ----------
def log_notification(incident_id, contact_id, contact_name, phone, channel, status, message, last_error="", attempts=1):
    with _lock:
        # Prevent duplicate successful/simulated sends for same incident+contact
        existing = _con.execute(
            "SELECT * FROM notifications WHERE incident_id=? AND contact_id=? AND status IN ('sent','simulated_sent')",
            (incident_id, contact_id)
        ).fetchone()
        if existing:
            return dict(existing), True
        cur = _con.execute("""
            INSERT INTO notifications(incident_id, contact_id, contact_name, phone, channel, status, message, attempts, last_error, ts)
            VALUES(?,?,?,?,?,?,?,?,?,?)
        """, (incident_id, contact_id, contact_name, phone, channel, status, message, attempts, last_error, time.time()))
        _con.commit()
        return dict(_con.execute("SELECT * FROM notifications WHERE id=?", (cur.lastrowid,)).fetchone()), False


def update_notification(nid, status, channel=None, last_error="", attempts=None):
    with _lock:
        r = _con.execute("SELECT * FROM notifications WHERE id=?", (nid,)).fetchone()
        if not r:
            return None
        _con.execute(
            "UPDATE notifications SET status=?, channel=?, last_error=?, attempts=?, ts=? WHERE id=?",
            (status, channel or r["channel"], last_error, attempts if attempts is not None else r["attempts"] + 1, time.time(), nid)
        )
        _con.commit()
        return dict(_con.execute("SELECT * FROM notifications WHERE id=?", (nid,)).fetchone())


def notifications(incident_id=None, limit=100):
    with _lock:
        if incident_id:
            rows = _con.execute("SELECT * FROM notifications WHERE incident_id=? ORDER BY id DESC LIMIT ?", (incident_id, limit)).fetchall()
        else:
            rows = _con.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


# ---------- V2X ----------
def save_v2x(msg):
    with _lock:
        try:
            _con.execute("""
                INSERT INTO v2x_messages(msg_id, sender_id, msg_type, lat, lon, ts, payload_json, signature_valid, simulated)
                VALUES(?,?,?,?,?,?,?,?,?)
            """, (msg["msg_id"], msg["sender_id"], msg["msg_type"], msg.get("lat"), msg.get("lon"),
                  msg["ts"], json.dumps(msg.get("payload", {})), 1 if msg.get("signature_valid", True) else 0,
                  1 if msg.get("simulated", True) else 0))
            _con.commit()
            return True
        except sqlite3.IntegrityError:
            return False


def v2x_messages(limit=50):
    with _lock:
        rows = _con.execute("SELECT * FROM v2x_messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["payload"] = json.loads(d.pop("payload_json") or "{}")
        except Exception:
            d["payload"] = {}
        d["signature_valid"] = bool(d.get("signature_valid"))
        d["simulated"] = bool(d.get("simulated"))
        out.append(d)
    return out
