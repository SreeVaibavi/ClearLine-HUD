# Hardware integration plan (planned, not built)

| Component | Role | Integration point |
|---|---|---|
| 77/80 GHz FMCW radar (front/rear) | Range and radial velocity for collision warning | Driver returns `{zone: {dist_m, rel_speed_ms, source}}` to replace `SimRadar`; fusion already raises radar events and takes max risk with camera |
| Blind-spot radar (left/right) | Rear-side approach detection | Same shape with zone `left`/`right` |
| GPS/GNSS | Position, speed, hazard mapping | NMEA over serial -> `SimGPS.set_real(lat, lon, speed_ms)` or new class |
| 6-axis IMU | Braking/acceleration | Return `ax..gz` and `hard_brake` |
| Ultrasonic | Short-range proximity | Add `ultrasonic` zones in `Sensors.read` and events in `fusion.py` |
| Cameras | Multi-direction vision | USB/CSI index or RTSP URL per view |
| Raspberry Pi 4 | Sensor gateway / light inference | Run `backend` with a smaller model (`imgsz` 320) |
| Jetson Orin Nano | Main inference unit (4 views) | Export YOLO to TensorRT; keep the same API |
| ESP32 / Teensy 4.1 | Real-time sensor I/O, serial/CAN bridge to the host | Send JSON lines to the host, driver reads them |
| OLED / physical HUD / combiner glass / projector | Display | Open `http://host:8000` full-screen on the HUD display (mirror-mode CSS needed for combiner projection) |

Retrofit use needs vehicle-specific mounting, camera and radar calibration, electromagnetic and safety validation.
