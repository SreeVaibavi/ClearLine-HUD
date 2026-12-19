# CLEARLINE HUD
**See the risk. Hear the warning. Drive safer.**

*Built for the Road Safety Innovation Challenge & Hackathon 2027*

> **Important honesty & safety notice:** ClearLine HUD is a software-first driver-assistance and post-accident emergency-workflow prototype. It does **not** guarantee accident prevention, has not been validated on live public roads, runs India **112** calling in **TEST MODE** during demos, and must **not** be relied upon as a certified safety-critical automotive system.

---

## 1. Theme and Problem
Indian roads present complex, mixed-traffic conditions where pedestrians, bicycles, motorcycles, auto-rickshaws, cars, buses, and trucks share narrow corridors alongside unmarked speed breakers, potholes, waterlogging, and sudden lane cut-ins. Most existing vehicles in India lack affordable Advanced Driver Assistance Systems (ADAS) or automatic post-crash emergency response—especially if a driver is unconscious or unable to reach a phone after a severe collision.

---

## 2. Solution Overview
ClearLine HUD is a modular, software-first AI road-safety prototype covering the full safety lifecycle:
- **BEFORE AN ACCIDENT:** Automatic laptop webcam (`FRONT`) live road monitoring via YOLOv8n + IoU object tracking, 4-stage predictive collision risk assessment, weather/visibility adaptation, experimental road-surface hazard heuristics, and persistent GPS Road Memory with multi-vehicle verification.
- **DURING A DANGEROUS SITUATION:** Clean, high-contrast AR-inspired HUD overlay with understandable severity levels (`NORMAL`, `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`) and simultaneous **10-language** Indian voice alerts (`en`, `hi`, `ta`, `te`, `kn`, `ml`, `bn`, `mr`, `gu`, `pa`).
- **AFTER AN ACCIDENT:** Two independent emergency activation paths—(A) multi-signal **Automatic Accident Detection** (does not wait for an unconscious driver) and (B) an always-visible **`I HAVE HAD AN ACCIDENT — SOS`** manual button—launching a dedicated high-stress Emergency Screen with GPS capture (or last-known fallback), India **112** test-mode workflow, contact notification tracking/offline queueing, and a large **`END CALL`** button.

---

## 3. How It Works
1. **Live Camera Capture (`frontend/app.js`, `backend/camera.py`)**:
   - On launch, the browser automatically requests `getUserMedia` permission and streams your laptop webcam as the **FRONT** camera (`POST /api/frame/front`).
   - Additional physical cameras, RTSP/HTTP streams, or recorded dashcam videos can be attached for `REAR`, `LEFT`, and `RIGHT` in **SETTINGS**. Single-webcam mode honestly reports `FRONT: LIVE` and `REAR/LEFT/RIGHT: NOT CONNECTED`.
2. **Real-Time Detection & Tracking (`backend/detector.py`, `backend/tracker.py`)**:
   - Runs `YOLOv8n` (`models/yolov8n.pt`) on live frames to detect cars, buses, trucks, motorcycles, bicycles, pedestrians, traffic lights (with red/yellow/green HSV detection), stop signs, animals, and obstacles.
   - Smooths bounding boxes and assigns persistent IDs across frames using IoU matching (`Tracker`), keeping positional history (`pos_hist`) and distance history (`hist`).
   - Optional road-damage YOLO model hook (`models/road_hazard.pt`); when absent, experimental classical-CV heuristics (`backend/road_hazards.py`, capped at `<= 0.40` confidence) flag potential potholes, speed breakers, cracks, and waterlogging.
3. **Predictive Risk & Visibility Adaptation (`backend/fusion.py`, `backend/predictive.py`, `backend/weather.py`)**:
   - Evaluates object trajectories across four stages (`OBJECT_DETECTED`, `POTENTIAL_HAZARD`, `COLLISION_RISK_PREDICTED`, `HIGH_PRIORITY_WARNING`) and suppresses probability outputs when tracking history is insufficient.
   - Measures brightness, contrast, dark-channel fog/haze, glare, and rain-streak hints to widen TTC safety margins in poor visibility.
   - Monocular pinhole size estimates are explicitly labelled as uncalibrated.
4. **GPS Road Memory & V2X (`backend/road_memory.py`, `backend/v2x.py`, `backend/db.py`)**:
   - Persists hazards in SQLite with 25 m haversine deduplication, observation counts, timestamps, severity, and independent-vehicle verification status, raising advance alerts within 120 m.
   - Validates simulated C-V2X / ITS-G5 packets via HMAC-SHA256 signatures, TTL freshness, and coordinate bounds.
5. **Emergency Lifecycle (`backend/accident.py`, `backend/emergency.py`, `backend/sensors.py`)**:
   - Fuses multi-axis IMU signals (acceleration, gyro, total g-force, roll/pitch, jerk) and camera corroboration while explicitly rejecting pothole vertical bumps and ordinary hard braking.
   - Severe impacts immediately trigger Emergency Mode; ambiguous jolts start a 10 s verification countdown that auto-escalates if the driver does not cancel.
   - Contact notifications support an authorized SMS/webhook URL, offline queueing, automatic retry on network recovery, and duplicate suppression.
6. **Ten-Language Voice Engine (`backend/messages.py`, `backend/alerts.py`)**:
   - Priority-queued alerts (`5` = emergency, `4` = imminent, ..., `1` = info) with cooldowns, duplicate suppression, and Web Speech API (`speechSynthesis`) playback in 10 Indian languages.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the module-by-module table.

---

## 4. Setup and Run

### Prerequisites
- Python **3.10+** (tested on Python 3.13)
- Modern Chromium-based browser (**Chrome** or **Edge**) for `getUserMedia` webcam and `speechSynthesis` TTS

### Install & Launch
```bash
git clone https://github.com/SreeVaibavi/ClearLine-HUD.git
cd ClearLine-HUD

python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python tools/download_models.py   # downloads models/yolov8n.pt if missing
python run.py                     # starts server and opens http://127.0.0.1:8000
```

Or launch directly on any free port with Uvicorn:
```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

### Webcam Permission Instructions
1. Open `http://localhost:8000` (or `http://127.0.0.1:8000`) in Chrome or Edge.
2. Click **Allow** when prompted for camera access — your laptop webcam starts automatically as `FRONT`.
3. If previously blocked, click the camera/lock icon in the address bar → set **Camera = Allow** → click **TRY WEBCAM AGAIN** or **RESTART CAMERA**.
4. Optional Driver Attention Camera is **off by default** and only starts if you explicitly click **ENABLE DRIVER CAMERA** in **SETTINGS**.
5. To test without a webcam, click **PLAY RECORDED SAMPLE** to run real YOLOv8n detection on `data/samples/demo_approach.mp4`.

### Testing & Benchmarking
```bash
# Run unit & API integration tests
python -m pytest tests -v

# Run real YOLOv8n benchmark on a video file
python tools/run_benchmark.py data/samples/demo_approach.mp4 --view front --out benchmark_results.json

# Evaluate precision/recall against human-annotated ground truth
python tools/evaluate.py ground_truth.json benchmark_results.json
```

### Emergency Test Mode Notice
Keep **Emergency TEST MODE** checked (enabled by default in **SETTINGS**) during all development and demonstrations so real **112** emergency services are never contacted.

---

## 5. Data and Components
- **Object Detection Model**: `models/yolov8n.pt` (Ultralytics YOLOv8n pre-trained on COCO; see [`docs/CREDITS.md`](docs/CREDITS.md)).
- **Optional Road-Hazard Model**: `models/road_hazard.pt` (not bundled; training guide in [`docs/TRAINING.md`](docs/TRAINING.md)).
- **Sample Smoke-Test Clip**: `data/samples/demo_approach.mp4` generated from `data/samples/bus.jpg` via `tools/make_demo_clip.py` (synthetic zoom clip for pipeline testing, not real road footage).
- **Persistence**: Local SQLite database (`data/clearline.db`, git-ignored) storing hazards, alert logs, incidents, emergency contacts, notifications, and V2X messages.
- **Planned Embedded Hardware Stack**: Front/rear/side cameras, 77/80 GHz FMCW & blind-spot radar, 6-axis IMU, GNSS/GPS, ESP32 / Teensy 4.1 CAN/serial bridge, Raspberry Pi 4 / NVIDIA Jetson Orin Nano, and OLED / combiner HUD display (documented in [`docs/HARDWARE.md`](docs/HARDWARE.md)).

---

## 6. Results and Limitations

### Observed Test & Benchmark Results
- **Automated Test Suite (`python -m pytest tests -v`)**: **20 / 20 tests passing** covering IoU tracking, collision risk filtering, weather detection, signal colour classification, 10-language dictionaries, predictive staging, road-memory deduplication & multi-vehicle verification, V2X HMAC validation, false-alarm rejection vs. severe crash detection, Manual SOS + `END CALL`, offline notification queueing, and FastAPI endpoints including JPEG frame ingestion.
- **Smoke Benchmark (`docs/SMOKE_TEST.md`)**: On `data/samples/demo_approach.mp4` (135 frames, 640 px wide, 1-CPU sandbox), measured 20.6 FPS, 42 ms mean YOLOv8n detection time, and 46.5 ms mean alert latency. *(Synthetic clip — does not measure real-road accuracy.)*

### Known Limitations
- **Monocular uncalibrated webcam**: Cannot measure exact metric distance, speed, or time-to-collision; estimates are heuristic approximations only.
- **Single laptop webcam**: Covers `FRONT` only; rear/left/right coverage requires connecting additional cameras or recorded video clips.
- **No bundled road-damage dataset/weights**: Potholes, cracks, speed breakers, and waterlogging currently rely on low-confidence (`<= 0.40`) classical-CV heuristics unless a trained `models/road_hazard.pt` is supplied.
- **OS Speech Voices**: All 10 native-script translations are built in, but Windows/browser TTS requires the corresponding OS language voice packs installed (otherwise the UI notifies you honestly and falls back to English audio while keeping native-script text on screen).
- **Desktop/Browser Telephony**: Browsers cannot silently dial `112` or dispatch ambulances; real deployment requires smartphone `TelecomManager` / `ACTION_CALL` integration and an authorized SMS/emergency gateway.

### Feature-by-Feature Status Report

#### 1. IMPLEMENTED AND TESTED
- Real laptop webcam auto-start (`getUserMedia`) + `START CAMERA` / `STOP CAMERA` / `RESTART CAMERA` controls and error handling.
- Real YOLOv8n COCO detection (`models/yolov8n.pt`) and multi-object IoU tracking (`backend/detector.py`, `backend/tracker.py`).
- Real-time collision risk engine + 4-stage predictive assessment (`backend/fusion.py`, `backend/predictive.py`).
- Traffic signal HSV colour detection and stop-sign alerts.
- Weather & visibility analysis with adaptive TTC safety margins (`backend/weather.py`).
- Persistent SQLite GPS Road Memory with deduplication, multi-vehicle verification, stale pruning, verify/dismiss/delete (`backend/road_memory.py`, `backend/db.py`).
- Always-visible Manual SOS button (`I HAVE HAD AN ACCIDENT — SOS`), high-contrast Emergency screen, `END CALL` workflow, contact management, offline queue & retry (`backend/emergency.py`).
- V2X HMAC-SHA256 validation, freshness & duplicate checks (`backend/v2x.py`).
- 10-language native-script alert dictionaries with priority, cooldowns, and dynamic switching (`backend/messages.py`, `backend/alerts.py`).
- Redesigned 5-section HUD (`LIVE MONITORING`, `ROAD MEMORY`, `EMERGENCY`, `VOICE & DEMO`, `SETTINGS`).

#### 2. IMPLEMENTED BUT NOT FULLY VERIFIED
- Live browser webcam detection in real on-road driving conditions and real-road precision/recall (no annotated Indian-road benchmark dataset bundled).
- Trained road-damage YOLO model hook (`models/road_hazard.pt`).
- Non-English OS TTS voice packs on machines without Indian-language speech packs installed.
- Optional local Driver Attention Camera (`backend/driver_monitor.py`) across diverse lighting/eyewear conditions.
- Live external SMS/webhook gateway delivery.

#### 3. SIMULATED FOR DEMONSTRATION
- Simulated IMU crash/bump/braking profiles (`SimIMU`), FMCW/blind-spot radar (`SimRadar`), and fallback loop GPS (`SimGPS`).
- Emergency **TEST MODE (112)** calling workflow.
- Multi-vehicle verification simulation and V2X peer packet simulation.
- All 20 clearly labelled `SIMULATED` demonstration scenarios in **VOICE & DEMO**.

#### 4. PENDING HARDWARE OR EXTERNAL SERVICE INTEGRATION
- Physical front/rear/left/right automotive cameras, 77/80 GHz FMCW & blind-spot radar, physical 6-axis IMU & GNSS, ESP32/Teensy bridge, Jetson Orin Nano / Raspberry Pi 4, OLED/windshield combiner HUD, C-V2X radio, authorized 112 telephony integration, and authorized SMS/dispatch gateway.

---

## 7. Demo and Pitch Links
- **GitHub Repository**: https://github.com/SreeVaibavi/ClearLine-HUD
- **Pitch & Demo Flow**: [`docs/PRESENTATION.md`](docs/PRESENTATION.md)
- **System Architecture**: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- **Hardware Integration Plan**: [`docs/HARDWARE.md`](docs/HARDWARE.md)
- **Pipeline Smoke Test**: [`docs/SMOKE_TEST.md`](docs/SMOKE_TEST.md)
- **Road-Hazard Training Guide**: [`docs/TRAINING.md`](docs/TRAINING.md)
- **UI Screenshots**: [`docs/screenshots/hud_early.png`](docs/screenshots/hud_early.png), [`docs/screenshots/hud_red_alert.png`](docs/screenshots/hud_red_alert.png)

---

## 8. Team and Responsibilities
- **SreeVaibavi** ([GitHub](https://github.com/SreeVaibavi)) — Project Creator, System Architecture, AI Detection & Risk Engine, Emergency Workflow, Multilingual Voice Alerts, UI/UX Design, and Hardware Roadmap for the **Road Safety Innovation Challenge & Hackathon 2027**.
- **Suvanikhaa Sree M** -Project Creator, System Architecture, AI Detection & Risk Engine, Emergency Workflow, Multilingual Voice Alerts, UI/UX Design, and Hardware Roadmap for the **Road Safety Innovation Challenge & Hackathon 2027**.
- **Kenny John H- Hardware Roadmap for the **Road Safety Innovation Challenge & Hackathon 2027& Idea&workflow.**
