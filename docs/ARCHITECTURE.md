# Architecture (Upgraded ClearLine HUD)

| Module | Role |
|---|---|
| `backend/camera.py` | Opens webcam index, video file (real-time paced, looping) or stream URL. One source per view (`front`/`rear`/`left`/`right`/`driver`). |
| `backend/detector.py` | YOLO (Ultralytics) detection; optional second model `models/road_hazard.pt` (pothole, crack, road_damaged, waterlogging, debris, speed_breaker, uneven_surface, loose_gravel); safe OpenCV HOG fallback if available. |
| `backend/tracker.py` | IoU tracker with per-group matching, smoothing, track age, distance history (`hist`), and trajectory position history (`pos_hist`). |
| `backend/predictive.py` | 4-stage predictive hazard engine (`OBJECT_DETECTED`, `POTENTIAL_HAZARD`, `COLLISION_RISK_PREDICTED`, `HIGH_PRIORITY_WARNING`), lateral velocity cut-in detection, collision probability only when sufficient tracking data exists. |
| `backend/fusion.py` | Central hazard intelligence engine: pinhole distance estimate, closing speed, TTC, adaptive weather TTC margin multiplier, corridor logic, per-view rules, stop sign & traffic signal events, radar/weather/road-hazard events. |
| `backend/weather.py` | Brightness, night, dark-channel fog, glare, rain-streak heuristic, waterlogging reflection hint, visibility score 0-100, reliability flag, and `adaptation` dict. |
| `backend/road_hazards.py` | Traffic-light HSV colour; experimental classical-CV heuristics for speed breaker, crossing, pothole (with severity), waterlogging, and cracks with temporal persistence. |
| `backend/road_memory.py` | Persistent SQLite road hazard memory with haversine deduplication, repeated obs tracking, multi-vehicle independent verification boost, stale pruning, and advance approach alerts. |
| `backend/v2x.py` | C-V2X / ITS-G5-inspired packet envelope with HMAC-SHA256 integrity checking, timestamp freshness, coordinate bounds, duplicate suppression, and Road Memory ingestion. |
| `backend/driver_monitor.py` | Optional local-only OpenCV Haar-cascade driver attention monitor (non-medical) + demo simulation triggers. |
| `backend/sensors.py` | Simulated GPS (with rich status enum & `last_known`), multi-axis IMU (hard brake + crash/bump simulation profiles), radar, and `HardwareStub` interfaces. |
| `backend/accident.py` | Multi-signal automatic crash detector combining accel, g-force, gyro, roll/pitch, jerk, and camera/radar corroboration; rejects vertical road bumps & ordinary hard brakes. |
| `backend/emergency.py` | Automatic Emergency Mode lifecycle: instant high-confidence activation (no SOS click needed), uncertain-event auto-escalating countdown, test-mode 112 call workflow, manual `END CALL` (preserves GPS & prevents redial), contact notification webhook + offline queue + retry + dedup. |
| `backend/alerts.py` | Priority (5 emergency ... 1 info), per-key cooldown, escalation bypass, latency measurement, direct emergency emit. |
| `backend/messages.py` | Native-script alert dictionary for 10 Indian languages (`en`, `hi`, `ta`, `te`, `kn`, `ml`, `bn`, `mr`, `gu`, `pa`) with English fallback tags. |
| `backend/scenarios.py` | 16 labelled `SIMULATED` demonstration scenarios covering Parts 21 end-to-end. |
| `backend/db.py` | SQLite persistence for `hazards`, `alerts`, `incidents`, `emergency_contacts`, `notifications`, and `v2x_messages` (with safe schema migration for existing DBs). |
| `backend/engine.py` | Single central processing loop coordinating all modules and publishing live state over WebSocket. |
| `backend/main.py` | FastAPI REST & WebSocket server (`/ws`, `/api/state`, `/api/config`, `/api/languages`, `/api/messages/{lang}`, `/api/source`, `/api/upload/{view}`, `/api/gps`, `/api/gps/unavailable`, `/api/sim/*`, `/api/hazards*`, `/api/contacts*`, `/api/incidents`, `/api/notifications`, `/api/emergency/*`, `/api/v2x*`, `/api/scenarios*`). |
| `frontend/` | Dark automotive ClearLine HUD with AR-inspired canvas overlays, 4 camera tiles, zone radar arcs, hazard map with verification rings, tabbed sidebar (`LIVE`, `MEMORY`, `EMERGENCY`, `VOICE & DEMO`), 10-language voice engine, and full-screen Emergency Mode overlay with `END CALL`. |

## Warning Hierarchy
- **GREEN:** Normal
- **YELLOW:** Caution
- **ORANGE:** Potential hazard / predicted risk
- **RED:** High-priority collision risk
- **EMERGENCY MODE:** Possible severe accident detected (automatic, full-screen red alert + 112 call test workflow + prominent `END CALL` button)
