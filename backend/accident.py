"""Automatic Accident Detection Engine.

Combines multi-signal IMU telemetry (longitudinal/lateral acceleration, vertical spike,
total g-force, gyroscope rate, roll/pitch orientation, jerk) with optional recent
camera/radar collision corroboration.

False-alarm prevention:
  - Single vertical spikes (potholes / speed breakers) are explicitly rejected.
  - Ordinary hard braking (~ -5.5 m/s^2) alone does NOT trigger Emergency Mode.
  - Uncertain moderate jolts enter a short verification window that AUTOMATICALLY
    escalates if the driver is unresponsive (never hangs waiting forever).
  - High-confidence severe impacts / rollovers enter Emergency Mode IMMEDIATELY
    without requiring manual SOS confirmation.
"""
import time


class AccidentDetector:
    def __init__(self):
        self.last_collision_ev_t = 0.0
        self.last_collision_type = None
        self.cooldown_until = 0.0

    def note_collision_warning(self, events):
        now = time.time()
        for e in events:
            if e.get("priority", 0) >= 4 and e.get("code") in (
                "front_collision", "rear_collision", "side_collision", "ped_risk",
                "radar_front", "radar_rear", "radar_left", "radar_right",
            ):
                self.last_collision_ev_t = now
                self.last_collision_type = e.get("code")

    def assess(self, imu, recent_events=None):
        if recent_events:
            self.note_collision_warning(recent_events)
        if not imu or time.time() < self.cooldown_until:
            return None

        ax = float(imu.get("ax", 0.0))
        ay = float(imu.get("ay", 0.0))
        az = float(imu.get("az", 9.81))
        gx = float(imu.get("gx", 0.0))
        gy = float(imu.get("gy", 0.0))
        gz = float(imu.get("gz", 0.0))
        pitch = abs(float(imu.get("pitch_deg", 0.0)))
        roll = abs(float(imu.get("roll_deg", 0.0)))
        total_g = float(imu.get("total_g", 1.0))
        jerk = abs(float(imu.get("jerk_ms3", 0.0)))
        sim_tag = imu.get("sim_crash_tag")

        horiz_mag = (ax * ax + ay * ay) ** 0.5
        vert_excess = abs(az - 9.81)
        gyro_mag = (gx * gx + gy * gy + gz * gz) ** 0.5
        camera_corroborated = (time.time() - self.last_collision_ev_t) <= 3.5

        # Explicit false-alarm rejection: vertical bump with low horizontal deceleration & normal orientation
        if vert_excess > 5.0 and horiz_mag < 6.0 and roll < 20 and pitch < 20:
            return {
                "triggered": False,
                "tier": "rejected_road_bump",
                "accident_type": "none",
                "severity": "NONE",
                "confidence": 0.12,
                "reason": "Vertical bump only (likely pothole or speed breaker) — rejected as crash.",
                "signals": self._sig_dict(ax, ay, az, total_g, roll, pitch, gyro_mag, jerk, camera_corroborated),
                "simulated": bool(sim_tag),
            }

        # Explicit false-alarm rejection: normal hard braking alone
        if -9.0 <= ax <= -3.5 and abs(ay) < 3.5 and roll < 15 and pitch < 15 and total_g < 1.5 and not camera_corroborated:
            return None

        # Multi-signal scoring
        score = 0.0
        signals = []

        if total_g >= 2.8:
            score += 0.45
            signals.append(f"extreme_g ({total_g:.1f}g)")
        elif total_g >= 2.2:
            score += 0.34
            signals.append(f"high_g ({total_g:.1f}g)")
        elif total_g >= 1.5:
            score += 0.18
            signals.append(f"elevated_g ({total_g:.1f}g)")

        if horiz_mag >= 20.0:
            score += 0.38
            signals.append(f"severe_decel ({horiz_mag:.1f} m/s²)")
        elif horiz_mag >= 13.0:
            score += 0.24
            signals.append(f"strong_decel ({horiz_mag:.1f} m/s²)")

        if roll >= 65.0 or pitch >= 55.0 or az < 0.0:
            score += 0.45
            signals.append(f"rollover_orientation (roll {roll:.0f}°)")
        elif roll >= 20.0 or pitch >= 12.0:
            score += 0.18
            signals.append(f"abnormal_tilt (roll {roll:.0f}° / pitch {pitch:.0f}°)")

        if gyro_mag >= 50.0:
            score += 0.22
            signals.append(f"high_angular_rate ({gyro_mag:.0f}°/s)")
        elif gyro_mag >= 20.0:
            score += 0.10
            signals.append(f"angular_jolt ({gyro_mag:.0f}°/s)")

        if jerk >= 35.0:
            score += 0.10
            signals.append(f"sharp_jerk ({jerk:.0f} m/s³)")

        if camera_corroborated:
            score += 0.22
            signals.append(f"camera_corroborated ({self.last_collision_type})")

        conf = round(min(0.98, score), 2)
        if conf < 0.40:
            return None

        # Classify likely accident type from directional signature
        if roll >= 65.0 or az < 0.0:
            atype = "rollover"
        elif abs(ay) >= 14.0 and abs(ay) > abs(ax):
            atype = "side_impact"
        elif ax >= 15.0:
            atype = "rear_impact"
        elif camera_corroborated and self.last_collision_type == "ped_risk":
            atype = "pedestrian_impact"
        elif ax <= -20.0:
            atype = "frontal_impact"
        elif sim_tag == "pedestrian_impact":
            atype = "pedestrian_impact"
        else:
            atype = "possible_collision"

        if conf >= 0.78 or atype == "rollover":
            tier = "immediate"
            severity = "SEVERE"
        elif conf >= 0.45:
            tier = "verify"
            severity = "HIGH" if conf >= 0.65 else "MODERATE"
        else:
            return None

        self.cooldown_until = time.time() + 4.0
        return {
            "triggered": True,
            "tier": tier,
            "accident_type": atype,
            "severity": severity,
            "confidence": conf,
            "reasons": signals,
            "signals": self._sig_dict(ax, ay, az, total_g, roll, pitch, gyro_mag, jerk, camera_corroborated),
            "simulated": imu.get("source") == "SIMULATED" or bool(sim_tag),
        }

    def _sig_dict(self, ax, ay, az, total_g, roll, pitch, gyro_mag, jerk, cam_ok):
        return {
            "ax": ax,
            "ay": ay,
            "az": az,
            "total_g": total_g,
            "roll_deg": round(roll, 1),
            "pitch_deg": round(pitch, 1),
            "gyro_mag_dps": round(gyro_mag, 1),
            "jerk_ms3": round(jerk, 1),
            "camera_corroborated": cam_ok,
        }
