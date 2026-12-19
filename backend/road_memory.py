"""Self-Learning GPS Road Memory & Multi-Vehicle Hazard Verification.

Stores detected hazards persistently in SQLite with geospatial deduplication,
tracks repeated observations and independent vehicles, manages stale entries,
and raises advance warnings when approaching previously recorded hazards.
"""
import time
from . import db, fusion


class RoadMemory:
    def __init__(self):
        self.last_record = {}     # key -> ts
        self.last_approach = {}   # hazard_id -> ts

    def record(self, hazards, view, gps, cfg, reporter_id=None):
        """Record detected road hazards into persistent road memory."""
        if not gps:
            return []
        saved = []
        now = time.time()
        veh = reporter_id or cfg.get("vehicle_id", "CL-VEH-001")
        merge_m = float(cfg.get("road_memory_merge_m", 25.0))
        for h in hazards:
            if h.get("type") == "crossing":
                continue
            key = f"{h['type']}:{veh}"
            if now - self.last_record.get(key, 0.0) < 10.0:
                continue
            self.last_record[key] = now
            row, merged = db.upsert_hazard(
                lat=gps["lat"],
                lon=gps["lon"],
                gps_source=gps.get("source", "SIMULATED"),
                typ=h["type"],
                conf=h.get("conf", 0.35),
                view=view,
                origin=h.get("origin", "heuristic"),
                severity=h.get("severity", "medium"),
                reporter_id=veh,
                merge_m=merge_m,
            )
            saved.append({"hazard": row, "merged": merged})
        return saved

    def report_external(self, lat, lon, typ, reporter_id, conf=0.65, severity="medium",
                        gps_source="SIMULATED", origin="multi_vehicle_sim", merge_m=25.0, notes=""):
        """Ingest a hazard report from another vehicle (real V2X or prototype multi-vehicle sim)."""
        return db.upsert_hazard(
            lat=float(lat),
            lon=float(lon),
            gps_source=gps_source,
            typ=typ,
            conf=float(conf),
            view="front",
            origin=origin,
            severity=severity,
            reporter_id=reporter_id,
            merge_m=merge_m,
            notes=notes,
        )

    def simulate_multi_vehicle_verification(self, gps, typ="pothole", severity="medium"):
        """Prototype demo helper: Vehicle A reports, Vehicle B independently verifies the same point."""
        if not gps:
            return None
        lat, lon = gps["lat"], gps["lon"]
        # Offset slightly ahead of current vehicle (~35m north-east)
        tlat, tlon = lat + 0.00028, lon + 0.00018
        r_a, m_a = self.report_external(
            tlat, tlon, typ, reporter_id="CL-VEH-A (SIM)", conf=0.55,
            severity=severity, gps_source="SIMULATED", origin="multi_vehicle_sim",
            notes="Simulated report from Vehicle A",
        )
        r_b, m_b = self.report_external(
            tlat + 0.00004, tlon - 0.00003, typ, reporter_id="CL-VEH-B (SIM)", conf=0.62,
            severity=severity, gps_source="SIMULATED", origin="multi_vehicle_sim",
            notes="Independent simulated verification from Vehicle B",
        )
        return {"vehicle_a": r_a, "vehicle_b": r_b, "merged_b": m_b}

    def approach_events(self, gps, cfg):
        """Return advance warning events for previously recorded non-stale hazards ahead."""
        if not gps or not cfg.get("road_memory_alerts", True):
            return [], []
        now = time.time()
        radius_m = float(cfg.get("road_memory_radius_m", 120.0))
        stale_days = float(cfg.get("road_memory_stale_days", 7.0))
        all_hz = db.hazards(limit=200, include_dismissed=False, stale_days=stale_days)
        nearby, events = [], []
        for h in all_hz:
            if h.get("stale"):
                continue
            d = db.haversine_m(gps["lat"], gps["lon"], h["lat"], h["lon"])
            if d <= radius_m:
                item = {**h, "distance_m": round(d, 1)}
                nearby.append(item)
                # Suppress repeating same memory alert while still near
                if now - self.last_approach.get(h["id"], 0.0) < 25.0:
                    continue
                # Only generate spoken warning for verified/repeated or recent fresh records
                is_verified = h["status"] == "verified"
                lvl = 2 if is_verified else 1
                pri = 3 if is_verified else 2
                src = f"MEMORY ({h['status'].upper()})"
                ev = fusion.ev(
                    "road_memory_ahead", "front", pri, lvl,
                    h["confidence"], h["type"], speak=True, src=src,
                    stage="POTENTIAL_HAZARD" if not is_verified else "COLLISION_RISK_PREDICTED",
                    reason=f"Previously recorded {h['type']} ~{int(d)}m ({h['unique_vehicles']} vehicle(s), {h['obs_count']} obs)",
                )
                ev["key"] = f"road_memory:{h['id']}"
                events.append(ev)
                self.last_approach[h["id"]] = now
        nearby.sort(key=lambda x: x["distance_m"])
        return nearby[:8], events
