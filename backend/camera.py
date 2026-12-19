import os, time
import cv2
from .config import UPLOAD_DIR, ROOT


def resolve(source):
    s = str(source).strip()
    if s.isdigit():
        return "webcam", int(s)
    if s.lower().startswith(("http://", "https://", "rtsp://")):
        return "stream", s
    for base in ("", UPLOAD_DIR, os.path.join(ROOT, "data", "samples")):
        p = os.path.join(base, s) if base else s
        if os.path.isfile(p):
            return "file", p
    return None, None


class VideoSource:
    def __init__(self, source, mirror=False):
        self.source = str(source)
        self.kind, target = resolve(source)
        self.ok = False
        self.looped = False
        self.mirror = mirror
        self.cap = None
        if self.kind is None:
            self.error = "Source not found"
            return
        self.cap = cv2.VideoCapture(target)
        if self.kind == "webcam":
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.ok = bool(self.cap.isOpened())
        self.error = None if self.ok else "Cannot open source (check camera permissions / index / URL)"
        self.fps = (self.cap.get(cv2.CAP_PROP_FPS) or 30.0) if self.ok else 30.0
        if self.fps < 1 or self.fps > 120:
            self.fps = 30.0
        self.vt = 0.0
        self.wall0 = time.time()

    def read(self):
        self.looped = False
        if not self.ok:
            return None, 0.0
        if self.kind == "file":
            want = time.time() - self.wall0
            guard = 0
            while guard < 400:
                guard += 1
                if not self.cap.grab():
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    self.vt, self.wall0, self.looped = 0.0, time.time(), True
                    want = 0.0
                    continue
                self.vt += 1.0 / self.fps
                if self.vt >= want:
                    break
            ok, frame = self.cap.retrieve()
            return (frame if ok else None), self.vt
        ok, frame = self.cap.read()
        if not ok:
            return None, time.time()
        if self.mirror:
            frame = cv2.flip(frame, 1)
        return frame, time.time()

    def release(self):
        if self.cap is not None:
            self.cap.release()
