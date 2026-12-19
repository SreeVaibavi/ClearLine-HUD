"""Builds a SYNTHETIC approach clip from a still image (a zoom-in simulates a closing object).
This is only a pipeline smoke-test clip, NOT real dashcam footage and NOT a validation dataset."""
import os, sys, urllib.request
import cv2, numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://github.com/ultralytics/assets/releases/download/v0.0.0/bus.jpg"
img_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data", "samples", "bus.jpg")
os.makedirs(os.path.dirname(img_path), exist_ok=True)
if not os.path.exists(img_path):
    urllib.request.urlretrieve(URL, img_path)
img = cv2.imread(img_path)
H, W = img.shape[:2]
out = os.path.join(ROOT, "data", "samples", "demo_approach.mp4")
vw = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), 15, (640, 480))
n = 15 * 9
for i in range(n):
    f = i / (n - 1)
    s = 0.28 * (1.55 / 0.28) ** (f ** 1.4)
    canvas = np.full((480, 640, 3), (58, 60, 62), np.uint8)
    canvas[:170] = (150, 150, 150)
    im = cv2.resize(img, (int(W * s * 0.5), int(H * s * 0.5)))
    ih, iw = im.shape[:2]
    ox, oy = 320 - iw // 2, 240 + int(60 * (1 - f)) - ih // 2
    sx0, sy0 = max(0, -ox), max(0, -oy)
    dx0, dy0 = max(0, ox), max(0, oy)
    w_ = min(iw - sx0, 640 - dx0)
    h_ = min(ih - sy0, 480 - dy0)
    if w_ > 0 and h_ > 0:
        canvas[dy0:dy0 + h_, dx0:dx0 + w_] = im[sy0:sy0 + h_, sx0:sx0 + w_]
    vw.write(canvas)
vw.release()
print("wrote", out)
