# Training the pothole / speed-breaker model
1. Pick datasets with a licence you may use (check each one; some are research-only). Examples to evaluate: public road-damage datasets (e.g. RDD-style sets), pothole sets on open dataset hubs, and your own labelled Indian-road footage.
2. Convert to YOLO format with classes `pothole`, `speed_breaker`.
3. `yolo detect train data=road.yaml model=yolov8n.pt imgsz=640 epochs=100`
4. Copy `best.pt` to `models/road_hazard.pt`. The detector loads it automatically; heuristics are bypassed when the model finds something.
5. Evaluate on videos not used in training with `tools/run_benchmark.py` and `tools/evaluate.py`. Record dataset names and licences in `docs/CREDITS.md`.
