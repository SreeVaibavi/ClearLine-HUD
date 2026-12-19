"""Optional Local Driver Attention Monitor.

Uses OpenCV built-in Haar cascades (face, eye, profile face) processed locally in memory.
Never stores driver camera frames, never sends them externally, and NEVER makes medical diagnoses.
Indicators require temporal persistence (multiple consecutive frames) before raising a warning.
"""
import time, os
import cv2


class DriverMonitor:
    def __init__(self):
        self.face_cascade = None
        self.eye_cascade = None
        self.profile_cascade = None
        self.available = False
        self._load()
        self.no_eye_since = None
        self.away_since = None
        self.sim_until = 0.0
        self.sim_kind = None
        self.last_status = self._idle_state()

    def _load(self):
        try:
            base = cv2.data.haarcascades
            fp = os.path.join(base, "haarcascade_frontalface_default.xml")
            ep = os.path.join(base, "haarcascade_eye.xml")
            pp = os.path.join(base, "haarcascade_profileface.xml")
            if os.path.exists(fp):
                self.face_cascade = cv2.CascadeClassifier(fp)
            if os.path.exists(ep):
                self.eye_cascade = cv2.CascadeClassifier(ep)
            if os.path.exists(pp):
                self.profile_cascade = cv2.CascadeClassifier(pp)
            self.available = self.face_cascade is not None and not self.face_cascade.empty()
        except Exception:
            self.available = False

    def _idle_state(self):
        return {
            "active": False,
            "simulated": False,
            "status": "OFF",
            "indicator": None,
            "message": "Driver camera not connected (optional).",
            "face_detected": False,
            "eyes_detected": 0,
            "local_only": True,
            "disclaimer": "Non-medical attention indicator only.",
        }

    def trigger_sim(self, kind="distraction", seconds=5.0):
        self.sim_kind = kind  # "distraction" | "eye_closure"
        self.sim_until = time.time() + seconds

    def analyze(self, frame=None):
        now = time.time()
        # Simulation mode for demonstration when no driver-facing camera is mounted
        if now < self.sim_until:
            is_drowsy = self.sim_kind == "eye_closure"
            st = {
                "active": True,
                "simulated": True,
                "status": "WARNING" if is_drowsy else "CAUTION",
                "indicator": "driver_drowsy" if is_drowsy else "driver_attention",
                "message": (
                    "SIMULATED: Prolonged eye closure indicator detected (non-medical)."
                    if is_drowsy
                    else "SIMULATED: Possible driver distraction / looking away from road."
                ),
                "face_detected": True,
                "eyes_detected": 0 if is_drowsy else 2,
                "local_only": True,
                "disclaimer": "Non-medical attention indicator only.",
            }
            self.last_status = st
            return st

        if frame is None:
            self.no_eye_since = None
            self.away_since = None
            self.last_status = self._idle_state()
            return self.last_status

        if not self.available:
            st = {**self._idle_state(), "active": True, "status": "UNAVAILABLE",
                  "message": "Haar cascade classifier unavailable on this environment."}
            self.last_status = st
            return st

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (320, max(1, int(320 * gray.shape[0] / max(1, gray.shape[1])))))
        faces = self.face_cascade.detectMultiScale(gray, 1.2, 5, minSize=(45, 45))

        indicator = None
        status = "NORMAL"
        msg = "Driver appears forward-facing (local estimate)."
        eyes_n = 0
        face_found = len(faces) > 0

        if face_found:
            self.away_since = None
            x, y, w, h = max(faces, key=lambda b: b[2] * b[3])
            upper = gray[y: y + int(h * 0.55), x: x + w]
            if self.eye_cascade is not None and upper.size > 0:
                eyes = self.eye_cascade.detectMultiScale(upper, 1.15, 4, minSize=(14, 14))
                eyes_n = len(eyes)
            if eyes_n == 0:
                self.no_eye_since = self.no_eye_since or now
                dur = now - self.no_eye_since
                if dur >= 2.5:
                    indicator = "driver_drowsy"
                    status = "WARNING"
                    msg = "Possible prolonged eye closure indicator — please stay alert."
                elif dur >= 1.2:
                    status = "CAUTION"
                    msg = "Eyes temporarily not visible (head pose / blink / lighting)."
            else:
                self.no_eye_since = None
        else:
            self.no_eye_since = None
            profiles = self.profile_cascade.detectMultiScale(gray, 1.2, 4, minSize=(40, 40)) if self.profile_cascade is not None else ()
            self.away_since = self.away_since or now
            dur = now - self.away_since
            if len(profiles) > 0 or dur >= 2.2:
                if dur >= 2.2:
                    indicator = "driver_attention"
                    status = "CAUTION"
                    msg = "Possible driver looking away from road — please refocus."
                else:
                    status = "MONITORING"
                    msg = "Driver face turned / temporarily outside frame."
            else:
                msg = "Face not detected in local frame."

        st = {
            "active": True,
            "simulated": False,
            "status": status,
            "indicator": indicator,
            "message": msg,
            "face_detected": face_found,
            "eyes_detected": eyes_n,
            "local_only": True,
            "disclaimer": "Non-medical attention indicator only.",
        }
        self.last_status = st
        return st
