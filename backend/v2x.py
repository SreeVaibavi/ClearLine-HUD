"""V2X Communication Prototype (C-V2X / ITS-G5-inspired architecture).

REAL HARDWARE NOTE:
  Actual cellular V2X (C-V2X PC5) or IEEE 802.11p (ITS-G5) radio hardware is NOT present
  on a standard laptop. This module implements a genuine message-validation, integrity-checking,
  deduplication, and local pub/sub prototype so future radio adapters can plug straight in.
  All peer messages generated here are explicitly labelled SIMULATED.
"""
import hashlib, hmac, json, time, uuid
from . import db

_SHARED_KEY = b"clearline-v2x-prototype-key-v1"
VALID_TYPES = {
    "HAZARD_REPORT", "HARD_BRAKE", "COLLISION_RISK",
    "OBSTRUCTION", "ROAD_CONDITION", "EMERGENCY_BROADCAST",
}


def _sign(body: dict) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(_SHARED_KEY, canonical, hashlib.sha256).hexdigest()[:24]


class V2XBus:
    def __init__(self):
        self.seen_ids = set()

    def build_packet(self, sender_id, msg_type, lat, lon, payload=None, simulated=True, ttl_s=30.0):
        body = {
            "msg_id": f"V2X-{uuid.uuid4().hex[:10].upper()}",
            "sender_id": str(sender_id),
            "msg_type": msg_type,
            "lat": round(float(lat), 6) if lat is not None else None,
            "lon": round(float(lon), 6) if lon is not None else None,
            "ts": round(time.time(), 3),
            "ttl_s": float(ttl_s),
            "payload": payload or {},
            "simulated": bool(simulated),
            "protocol": "C-V2X/ITS-G5-PROTOTYPE",
        }
        return {**body, "sig": _sign(body)}

    def validate(self, pkt: dict):
        if not isinstance(pkt, dict):
            return False, "invalid_format"
        if pkt.get("msg_type") not in VALID_TYPES:
            return False, "unsupported_type"
        mid = pkt.get("msg_id")
        if not mid or mid in self.seen_ids:
            return False, "duplicate_msg_id"
        now = time.time()
        ts = float(pkt.get("ts") or 0)
        ttl = float(pkt.get("ttl_s") or 30.0)
        if abs(now - ts) > max(ttl, 60.0):
            return False, "expired_timestamp"
        lat, lon = pkt.get("lat"), pkt.get("lon")
        if lat is not None and not (-90.0 <= float(lat) <= 90.0):
            return False, "invalid_lat"
        if lon is not None and not (-180.0 <= float(lon) <= 180.0):
            return False, "invalid_lon"
        body = {k: v for k, v in pkt.items() if k != "sig"}
        sig_ok = hmac.compare_digest(str(pkt.get("sig", "")), _sign(body))
        if not sig_ok:
            return False, "bad_signature"
        return True, "ok"

    def receive(self, pkt: dict, road_memory=None):
        ok, reason = self.validate(pkt)
        if not ok:
            return False, reason, None
        self.seen_ids.add(pkt["msg_id"])
        if len(self.seen_ids) > 500:
            self.seen_ids = set(list(self.seen_ids)[-250:])
        rec = {
            "msg_id": pkt["msg_id"],
            "sender_id": pkt["sender_id"],
            "msg_type": pkt["msg_type"],
            "lat": pkt.get("lat"),
            "lon": pkt.get("lon"),
            "ts": pkt["ts"],
            "payload": pkt.get("payload", {}),
            "signature_valid": True,
            "simulated": pkt.get("simulated", True),
        }
        stored = db.save_v2x(rec)
        if not stored:
            return False, "duplicate_db", None
        # Feed verified hazard reports into Road Memory
        if road_memory is not None and pkt["msg_type"] in ("HAZARD_REPORT", "OBSTRUCTION", "ROAD_CONDITION"):
            if pkt.get("lat") is not None and pkt.get("lon") is not None:
                p = pkt.get("payload", {})
                road_memory.report_external(
                    lat=pkt["lat"],
                    lon=pkt["lon"],
                    typ=p.get("hazard_type", "road_damaged"),
                    reporter_id=pkt["sender_id"],
                    conf=float(p.get("conf", 0.65)),
                    severity=p.get("severity", "medium"),
                    gps_source="SIMULATED" if pkt.get("simulated", True) else "V2X",
                    origin="v2x_sim" if pkt.get("simulated", True) else "v2x",
                    notes=f"V2X {pkt['msg_type']} from {pkt['sender_id']}",
                )
        return True, "accepted", rec

    def recent(self, limit=25):
        return db.v2x_messages(limit=limit)
