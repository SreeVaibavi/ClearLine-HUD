import os, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
dst = os.path.join(ROOT, "models", "yolov8n.pt")
os.makedirs(os.path.dirname(dst), exist_ok=True)
if not os.path.exists(dst):
    urllib.request.urlretrieve("https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt", dst)
print("model ready:", dst)
