import math, time, random

# Default simulated urban loop in Chennai (clearly labelled SIMULATED)
ROUTE = [
    (13.0827, 80.2707),
    (13.0850, 80.2760),
    (13.0890, 80.2790),
    (13.0920, 80.2740),
    (13.0880, 80.2690),
]


class SensorBase:
    source = "NONE"


class SimGPS(SensorBase):
    source = "SIMULATED"

    def __init__(self, speed_kmh=28.0):
        self.speed = speed_kmh
        self.pos = 0.0
        self.t0 = time.time()
        self.real = None
        self.real_t = 0.0
        self.last_known = None
        self.force_unavailable = False

    def set_real(self, lat, lon, speed_ms=None, acc=None):
        now = time.time()
        rec = {
            "lat": float(lat),
            "lon": float(lon),
            "speed_kmh": float((speed_ms or 0.0) * 3.6),
            "acc": float(acc) if acc is not None else None,
            "ts": now,
            "source": "DEVICE GPS",
            "simulated": False,
        }
        self.real = rec
        self.real_t = now
        self.last_known = dict(rec)

    def set_unavailable(self, unavailable: bool):
        self.force_unavailable = bool(unavailable)

    def status_from_reading(self, g):
        if g is None:
            return "UNAVAILABLE"
        if g.get("simulated"):
            return "SIMULATED"
        acc = g.get("acc")
        if acc is not None and acc > 35:
            return "LOW_ACCURACY"
        return "CONNECTED"

    def read(self, allow_sim=True):
        if self.force_unavailable:
            return None
        now = time.time()
        if self.real and now - self.real_t < 8.0:
            acc = self.real.get("acc")
            status = "LOW_ACCURACY" if (acc is not None and acc > 35) else "CONNECTED"
            out = {**self.real, "status": status, "live": True}
            self.last_known = dict(out)
            return out
        if not allow_sim:
            return None
        segs = list(zip(ROUTE, ROUTE[1:] + ROUTE[:1]))
        lens = [math.hypot((b[0] - a[0]) * 110540, (b[1] - a[1]) * 111320 * math.cos(math.radians(a[0]))) for a, b in segs]
        total = sum(lens)
        d = ((now - self.t0) * self.speed / 3.6) % total
        for (a, b), L in zip(segs, lens):
            if d <= L:
                f = d / L
                out = {
                    "lat": a[0] + (b[0] - a[0]) * f,
                    "lon": a[1] + (b[1] - a[1]) * f,
                    "speed_kmh": self.speed,
                    "acc": 8.0,
                    "ts": now,
                    "source": "SIMULATED",
                    "status": "SIMULATED",
                    "simulated": True,
                    "live": True,
                }
                self.last_known = dict(out)
                return out
            d -= L
        return None


class SimIMU(SensorBase):
    source = "SIMULATED"

    def __init__(self):
        self.brake_until = 0.0
        self.crash_profile = None  # dict(type, start, dur)
        self.last_ax = 0.0
        self.last_t = time.time()

    def trigger_brake(self, seconds=1.2):
        self.brake_until = time.time() + seconds

    def trigger_crash(self, crash_type="frontal_impact", seconds=2.5):
        """Simulate multi-axis IMU signatures for testing automatic accident detection."""
        self.crash_profile = {"type": crash_type, "start": time.time(), "dur": seconds}

    def clear_crash(self):
        self.crash_profile = None

    def read(self):
        now = time.time()
        dt = max(0.05, now - self.last_t)
        n = lambda s: random.gauss(0, s)

        ax, ay, az = n(0.15), n(0.1), 9.81 + n(0.05)
        gx, gy, gz = n(0.5), n(0.5), n(0.8)
        pitch_deg, roll_deg = n(0.4), n(0.4)
        hard_brake = now < self.brake_until
        sim_crash_tag = None

        if hard_brake:
            ax = -5.5 + n(0.4)

        if self.crash_profile:
            el = now - self.crash_profile["start"]
            if el > self.crash_profile["dur"]:
                self.crash_profile = None
            else:
                ct = self.crash_profile["type"]
                sim_crash_tag = ct
                # Peak pulse during first 0.7s, decaying afterwards
                env = 1.0 if el < 0.7 else max(0.15, 1.0 - (el - 0.7) / max(0.5, self.crash_profile["dur"] - 0.7))
                if ct == "frontal_impact":
                    ax = -28.0 * env + n(0.8)
                    ay = 3.5 * env + n(0.6)
                    az = 11.5 * env + n(0.5)
                    gy = 38.0 * env + n(2.0)
                    pitch_deg = -14.0 * env
                    hard_brake = True
                elif ct == "rear_impact":
                    ax = 26.5 * env + n(0.8)
                    ay = -2.0 * env + n(0.5)
                    az = 10.8 * env + n(0.5)
                    gy = -32.0 * env + n(2.0)
                    pitch_deg = 12.0 * env
                elif ct == "side_impact":
                    ax = -6.0 * env + n(0.5)
                    ay = 25.0 * env + n(0.8)
                    az = 11.2 * env + n(0.5)
                    gx = 55.0 * env + n(2.0)
                    gz = 42.0 * env + n(2.0)
                    roll_deg = 28.0 * env
                elif ct == "rollover":
                    ax = -14.0 * env + n(0.7)
                    ay = 18.0 * env + n(0.7)
                    az = -6.5 * env + n(0.6)
                    gx = 115.0 * env + n(4.0)
                    gy = 40.0 * env + n(2.0)
                    roll_deg = 108.0 * min(1.0, el / 0.6)
                    pitch_deg = 18.0 * env
                elif ct == "pedestrian_impact":
                    ax = -16.5 * env + n(0.6)
                    ay = 1.5 * env + n(0.4)
                    az = 10.5 * env + n(0.4)
                    hard_brake = True
                elif ct == "uncertain_jolt":
                    # Moderate ambiguous event — triggers verification window, not instant call
                    ax = -12.5 * env + n(0.5)
                    ay = 6.5 * env + n(0.4)
                    az = 14.5 * env + n(0.4)
                    gx = 22.0 * env + n(1.5)
                    roll_deg = 9.0 * env
                elif ct == "pothole_bump":
                    # Sharp vertical spike ONLY — must NOT trigger accident mode!
                    ax = -1.2 + n(0.3)
                    ay = 0.8 + n(0.3)
                    az = 19.5 * env + n(0.5)
                    gy = 8.0 * env

        jerk = (ax - self.last_ax) / dt
        self.last_ax = ax
        self.last_t = now
        total_g = math.sqrt(ax * ax + ay * ay + az * az) / 9.81

        return {
            "ax": round(ax, 2),
            "ay": round(ay, 2),
            "az": round(az, 2),
            "gx": round(gx, 2),
            "gy": round(gy, 2),
            "gz": round(gz, 2),
            "pitch_deg": round(pitch_deg, 1),
            "roll_deg": round(roll_deg, 1),
            "total_g": round(total_g, 2),
            "jerk_ms3": round(jerk, 1),
            "hard_brake": hard_brake,
            "sim_crash_tag": sim_crash_tag,
            "source": "SIMULATED",
        }


class SimRadar(SensorBase):
    source = "SIMULATED"

    def __init__(self):
        self.events = {}

    def trigger(self, zone, seconds=8.0, obj_type="vehicle", start_dist=45.0, rel_speed=5.0):
        self.events[zone] = {
            "t0": time.time(),
            "dur": seconds,
            "obj_type": obj_type,
            "start_dist": start_dist,
            "rel_speed": rel_speed,
        }

    def read(self):
        out = {}
        now = time.time()
        for z, ev in list(self.events.items()):
            el = now - ev["t0"]
            if el > ev["dur"]:
                del self.events[z]
                continue
            f = el / ev["dur"]
            dist = max(1.5, ev["start_dist"] - (ev["start_dist"] - 4.0) * f + random.gauss(0, 0.2))
            out[z] = {
                "dist_m": round(dist, 2),
                "rel_speed_ms": round(ev["rel_speed"] + random.gauss(0, 0.1), 2),
                "obj_type": ev["obj_type"],
                "source": "SIM-RADAR",
            }
        return out


class HardwareStub:
    """Interface for real sensors. Implement read() with the same return shape as the Sim* classes.
    Radar: {zone: {dist_m, rel_speed_ms, source}}; GPS: {lat, lon, speed_kmh, acc, status, source}; IMU: {ax..gz, roll_deg, pitch_deg, total_g, hard_brake}."""
    source = "HARDWARE"

    def read(self):
        raise NotImplementedError("Connect the physical sensor driver here (serial/CAN/I2C/SPI).")


class Sensors:
    def __init__(self):
        self.gps, self.imu, self.radar = SimGPS(), SimIMU(), SimRadar()

    def read(self, allow_sim=True):
        gps = self.gps.read(allow_sim=allow_sim)
        if allow_sim:
            return {
                "gps": gps,
                "gps_status": self.gps.status_from_reading(gps),
                "gps_last_known": self.gps.last_known,
                "imu": self.imu.read(),
                "radar": self.radar.read(),
                "radar_source": self.radar.source,
                "imu_source": self.imu.source,
            }
        return {
            "gps": gps,
            "gps_status": self.gps.status_from_reading(gps),
            "gps_last_known": self.gps.last_known,
            "imu": None,
            "radar": {},
            "radar_source": "OFF",
            "imu_source": "OFF",
        }
