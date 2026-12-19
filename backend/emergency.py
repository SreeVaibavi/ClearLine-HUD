"""Automatic Emergency Response & Call Workflow (India 112 / 108 ecosystem).

HONEST PLATFORM RESTRICTIONS:
  1. A desktop/browser Python prototype CANNOT place a real cellular call to 112 without
     authorized smartphone telephony integration (Android TelecomManager / Intent or iOS).
     In prototype mode, calls are initiated in TEST_MODE and explicitly labelled so.
  2. There is NO unauthenticated public Indian government emergency dispatch API.
     Never claim an ambulance was dispatched without confirmation from an authorized service.
  3. Emergency contact notifications send a real HTTP POST if the user configures an
     authorized SMS/webhook URL. Otherwise they are logged as SIMULATED_TEST (never claimed delivered).
  4. Offline handling queues notifications with retry support when connectivity returns.

CRITICAL SAFETY BEHAVIOUR:
  - High-confidence severe accidents IMMEDIATELY activate Emergency Mode & call workflow
    WITHOUT waiting for the driver to press SOS or touch the screen.
  - Uncertain events use a short verification countdown; if nobody responds, it
    AUTOMATICALLY escalates to Emergency Mode.
  - Once active, the emergency call is NEVER auto-cancelled due to driver unresponsiveness.
  - Pressing END CALL records the cancellation, preserves GPS & incident record, and does
    NOT repeatedly redial.
"""
import json, time, urllib.request, uuid
from . import db, messages


class EmergencyManager:
    def __init__(self):
        self.mode = "NORMAL"  # NORMAL | VERIFYING | EMERGENCY
        self.active_incident = None
        self.verify_deadline = None
        self.pending_detection = None
        self.last_ended_ts = 0.0
        self.redial_blocked_for_incident = set()

    def _capture_location(self, gps, last_known):
        if gps:
            lat, lon = float(gps["lat"]), float(gps["lon"])
            acc = gps.get("acc")
            status = gps.get("status") or ("SIMULATED" if gps.get("simulated") else "CONNECTED")
            link = f"https://maps.google.com/?q={lat:.6f},{lon:.6f}"
            return lat, lon, acc, status, True, link
        if last_known:
            lat, lon = float(last_known["lat"]), float(last_known["lon"])
            acc = last_known.get("acc")
            link = f"https://maps.google.com/?q={lat:.6f},{lon:.6f}"
            return lat, lon, acc, "LAST_KNOWN", False, link
        return None, None, None, "UNAVAILABLE", False, None

    def _build_message(self, inc, vehicle_info=""):
        ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(inc["ts"]))
        if inc["lat"] is not None and inc["lon"] is not None:
            loc_str = f"{inc['lat']:.6f}, {inc['lon']:.6f} ({inc['gps_status']})"
            map_str = inc["map_link"] or "Unavailable"
        else:
            loc_str = "GPS unavailable (no fix or saved location)"
            map_str = "Unavailable"
        prefix = "[TEST SIMULATION] " if inc.get("simulated") else ""
        parts = [
            f"{prefix}EMERGENCY: A possible severe vehicle accident has been detected.",
            f"Incident ID: {inc['id']}",
            f"Location: {loc_str}",
            f"Map: {map_str}",
            f"Time: {ts_str}",
            f"Accident type: {inc['accident_type'].replace('_', ' ')}",
            f"Severity: {inc['severity']} (confidence {int(inc['confidence'] * 100)}%)",
        ]
        if vehicle_info:
            parts.append(f"Vehicle: {vehicle_info}")
        parts.append("Please contact emergency services (112) and check on the occupants.")
        return "\n".join(parts)

    def handle_detection(self, det, gps, last_known, cfg, alert_mgr=None):
        """Process a crash detection result from AccidentDetector."""
        if not det or not det.get("triggered"):
            return None
        if self.mode == "EMERGENCY":
            # Do not overwrite or redial while already in emergency mode
            return None
        if time.time() - self.last_ended_ts < 8.0:
            return None

        if det["tier"] == "immediate":
            return self.activate_emergency(det, gps, last_known, cfg, alert_mgr=alert_mgr)

        # Uncertain event: start short verification countdown (auto-escalates if unresponsive!)
        if self.mode == "NORMAL":
            win_s = float(cfg.get("emergency_verify_window_s", 10.0))
            self.mode = "VERIFYING"
            self.verify_deadline = time.time() + win_s
            self.pending_detection = det
            if alert_mgr:
                alert_mgr.emit_direct("accident_verify", "all", 5, 3, cfg, conf=det["confidence"], source="CRASH-DETECT")
            return {"event": "verifying", "deadline": self.verify_deadline, "detection": det}
        return None

    def tick(self, gps, last_known, cfg, alert_mgr=None):
        """Called every engine step to auto-escalate expired verification windows."""
        if self.mode == "VERIFYING" and self.verify_deadline and time.time() >= self.verify_deadline:
            det = self.pending_detection or {
                "accident_type": "possible_collision",
                "severity": "HIGH",
                "confidence": 0.65,
                "signals": {},
                "reasons": ["verification_window_expired_no_response"],
                "simulated": True,
            }
            det = {**det, "escalated_no_response": True}
            self.pending_detection = None
            self.verify_deadline = None
            return self.activate_emergency(det, gps, last_known, cfg, alert_mgr=alert_mgr)
        return None

    def cancel_verification(self, cfg):
        """Allow driver to cancel ONLY during the uncertain-event verification window."""
        if self.mode != "VERIFYING":
            return False, "No active verification window"
        det = self.pending_detection or {}
        inc_id = f"CL-CANCEL-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
        db.save_incident({
            "id": inc_id,
            "ts": time.time(),
            "gps_status": "CANCELLED",
            "accident_type": det.get("accident_type", "uncertain_jolt"),
            "severity": "CANCELLED",
            "confidence": det.get("confidence", 0.0),
            "signals": det.get("signals", {}),
            "status": "cancelled_by_user",
            "call_status": "NOT_INITIATED",
            "call_number": cfg.get("emergency_number", "112"),
            "cancelled_by_user": True,
            "vehicle_id": cfg.get("vehicle_id", "CL-VEH-001"),
            "simulated": det.get("simulated", True),
            "notes": "Driver cancelled during uncertain-event verification window.",
        })
        self.mode = "NORMAL"
        self.verify_deadline = None
        self.pending_detection = None
        self.last_ended_ts = time.time()
        return True, "Verification cancelled and recorded."

    def activate_emergency(self, det, gps, last_known, cfg, alert_mgr=None):
        """Immediately enter Emergency Mode, capture GPS, initiate 112 call workflow, notify contacts."""
        now = time.time()
        self.mode = "EMERGENCY"
        self.verify_deadline = None
        self.pending_detection = None

        lat, lon, acc, gps_status, gps_live, map_link = self._capture_location(gps, last_known)
        inc_id = f"CL-INC-{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}-{uuid.uuid4().hex[:4].upper()}"
        call_num = str(cfg.get("emergency_number", "112"))
        test_mode = bool(cfg.get("emergency_test_mode", True))
        call_status = "TEST_MODE_CALL_INITIATED" if test_mode else "PLATFORM_PERMISSION_REQUIRED"

        inc = {
            "id": inc_id,
            "ts": now,
            "lat": lat,
            "lon": lon,
            "gps_status": gps_status,
            "gps_acc": acc,
            "gps_live": gps_live,
            "map_link": map_link,
            "accident_type": det.get("accident_type", "possible_collision"),
            "severity": det.get("severity", "SEVERE"),
            "confidence": float(det.get("confidence", 0.0)),
            "signals": det.get("signals", {}),
            "reasons": det.get("reasons", []),
            "status": "active",
            "activation_mode": det.get("activation_mode", "AUTOMATIC"),
            "headline": det.get("headline", "SEVERE ACCIDENT DETECTED"),
            "occupant_instructions": (
                "If you are safe and do not need help, press END CALL. "
                "If anyone is injured or cannot move, stay calm and keep your line ready for emergency responders."
            ),
            "call_status": call_status,
            "call_number": call_num,
            "tel_uri": f"tel:{call_num}",
            "call_note": (
                f"TEST MODE: No real call to {call_num} was placed. "
                f"On a phone or permitted device, tap the Call {call_num} link."
                if test_mode
                else f"Laptop/browser security blocks silent cellular calls to {call_num}. Use the Call {call_num} action on a phone."
            ),
            "call_ended_ts": None,
            "call_end_reason": "",
            "cancelled_by_user": False,
            "vehicle_id": cfg.get("vehicle_id", "CL-VEH-001"),
            "simulated": bool(det.get("simulated", True)),
            "ambulance_number_ref": str(cfg.get("ambulance_number", "108")),
            "notes": "Manual SOS button pressed." if det.get("activation_mode") == "MANUAL_SOS" else (
                "Auto-escalated after no driver response." if det.get("escalated_no_response") else "Immediate automatic activation."
            ),
            "notifications": [],
        }
        db.save_incident(inc)
        self.active_incident = inc

        # Emit high-priority multilingual voice alerts immediately
        spoken = []
        if alert_mgr:
            code = "manual_sos_activated" if inc["activation_mode"] == "MANUAL_SOS" else "accident_detected"
            spoken.append(alert_mgr.emit_direct(code, "all", 5, 3, cfg, conf=inc["confidence"], source="EMERGENCY"))
            if not gps_live and lat is None:
                spoken.append(alert_mgr.emit_direct("gps_unavailable", "all", 4, 2, cfg, conf=1.0, source="GPS"))
            if not cfg.get("network_available", True):
                spoken.append(alert_mgr.emit_direct("network_unavailable", "all", 4, 2, cfg, conf=1.0, source="NETWORK"))
            spoken.append(alert_mgr.emit_direct("emergency_call_initiated", "all", 5, 3, cfg, conf=1.0, source="EMERGENCY"))

        # Notify registered emergency contacts
        inc["notifications"] = self._notify_contacts(inc, cfg)
        return {"event": "emergency_activated", "incident": inc, "spoken": spoken}

    def activate_manual_sos(self, gps, last_known, cfg, alert_mgr=None):
        """Manual Emergency / SOS activation from the always-visible button."""
        det = {
            "triggered": True,
            "tier": "immediate",
            "activation_mode": "MANUAL_SOS",
            "headline": "MANUAL SOS ACTIVATED",
            "accident_type": "manual_sos",
            "severity": "CRITICAL",
            "confidence": 1.0,
            "signals": {"trigger": "manual_sos_button"},
            "reasons": ["Occupant pressed I HAVE HAD AN ACCIDENT — SOS"],
            "simulated": bool(cfg.get("emergency_test_mode", True)),
        }
        return self.activate_emergency(det, gps, last_known, cfg, alert_mgr=alert_mgr)

    def _notify_contacts(self, inc, cfg):
        contacts = db.contacts()
        if not contacts:
            return []
        webhook_url = str(cfg.get("emergency_webhook_url", "")).strip()
        net_ok = bool(cfg.get("network_available", True))
        results = []
        for c in contacts:
            v_info = " · ".join(x for x in [c.get("vehicle_model"), c.get("vehicle_color"), c.get("vehicle_reg")] if x)
            msg = self._build_message(inc, vehicle_info=v_info)
            if not net_ok:
                rec, dup = db.log_notification(
                    inc["id"], c["id"], c["name"], c["phone"],
                    "queued_offline", "queued", msg, last_error="Network unavailable"
                )
                results.append({**rec, "duplicate": dup})
                continue
            if webhook_url:
                try:
                    payload = json.dumps({
                        "incident_id": inc["id"],
                        "to_name": c["name"],
                        "to_phone": c["phone"],
                        "role": c["role"],
                        "message": msg,
                        "lat": inc["lat"],
                        "lon": inc["lon"],
                        "map_link": inc["map_link"],
                        "simulated": inc["simulated"],
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        webhook_url, data=payload,
                        headers={"Content-Type": "application/json"}, method="POST"
                    )
                    with urllib.request.urlopen(req, timeout=4.0) as resp:
                        status = "sent" if 200 <= resp.status < 300 else "failed"
                        err = "" if status == "sent" else f"HTTP {resp.status}"
                    rec, dup = db.log_notification(
                        inc["id"], c["id"], c["name"], c["phone"], "webhook", status, msg, last_error=err
                    )
                except Exception as e:
                    rec, dup = db.log_notification(
                        inc["id"], c["id"], c["name"], c["phone"], "webhook", "queued", msg, last_error=str(e)[:120]
                    )
                results.append({**rec, "duplicate": dup})
            else:
                # No external SMS/webhook configured: honestly log as SIMULATED_TEST
                rec, dup = db.log_notification(
                    inc["id"], c["id"], c["name"], c["phone"],
                    "simulated_test", "simulated_sent", msg,
                    last_error="No SMS/webhook configured — test record only (not externally delivered)."
                )
                results.append({**rec, "duplicate": dup})
        return results

    def retry_queued_notifications(self, cfg):
        """Retry queued offline notifications when connectivity returns."""
        if not cfg.get("network_available", True):
            return {"retried": 0, "reason": "network_unavailable"}
        webhook_url = str(cfg.get("emergency_webhook_url", "")).strip()
        queued = [n for n in db.notifications(limit=100) if n["status"] == "queued"]
        retried = 0
        for n in queued:
            if webhook_url:
                try:
                    payload = json.dumps({
                        "incident_id": n["incident_id"],
                        "to_name": n["contact_name"],
                        "to_phone": n["phone"],
                        "message": n["message"],
                        "retry": True,
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        webhook_url, data=payload,
                        headers={"Content-Type": "application/json"}, method="POST"
                    )
                    with urllib.request.urlopen(req, timeout=4.0) as resp:
                        st = "sent" if 200 <= resp.status < 300 else "failed"
                        db.update_notification(n["id"], st, "webhook", "" if st == "sent" else f"HTTP {resp.status}")
                        retried += 1
                except Exception as e:
                    db.update_notification(n["id"], "queued", "webhook", str(e)[:120])
            else:
                db.update_notification(
                    n["id"], "simulated_sent", "simulated_test",
                    "Network restored — logged as simulated test (no SMS/webhook configured)."
                )
                retried += 1
        return {"retried": retried}

    def end_call(self, cfg, reason="Ended by occupant", alert_mgr=None):
        """Manual END CALL action. Preserves GPS & incident record and does NOT redial."""
        if not self.active_incident:
            return False, "No active emergency call", None
        now = time.time()
        inc = self.active_incident
        inc["call_status"] = "ENDED_BY_USER"
        inc["call_ended_ts"] = now
        inc["call_end_reason"] = reason
        inc["status"] = "call_ended_by_user"
        inc["cancelled_by_user"] = True
        db.save_incident(inc)
        self.redial_blocked_for_incident.add(inc["id"])
        self.last_ended_ts = now
        self.mode = "NORMAL"
        if alert_mgr:
            alert_mgr.emit_direct("emergency_call_ended", "all", 4, 2, cfg, conf=1.0, source="EMERGENCY")
        saved = dict(inc)
        self.active_incident = None
        return True, "Emergency call ended. Incident and GPS location remain saved.", saved

    def state(self):
        return {
            "mode": self.mode,
            "verify_remaining_s": round(max(0.0, self.verify_deadline - time.time()), 1) if self.verify_deadline else None,
            "pending_detection": self.pending_detection,
            "active_incident": self.active_incident,
            "recent_incidents": db.incidents(limit=15),
            "contacts_count": len(db.contacts()),
            "queued_notifications": sum(1 for n in db.notifications(limit=100) if n["status"] == "queued"),
        }
