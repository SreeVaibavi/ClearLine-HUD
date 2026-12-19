# Pipeline smoke test (NOT a validation)
Run in a 1-CPU sandbox with `tools/run_benchmark.py data/samples/demo_approach.mp4`. The clip is synthetic (a still photo zoomed to mimic an approaching bus), so these numbers only show that the pipeline runs end to end. They say nothing about accuracy on real roads.

| Measure | Value |
|---|---|
| Frames processed | 135 (640 px wide) |
| Processing speed | 20.6 FPS (1 view, CPU) |
| YOLOv8n detection time | 42 ms mean, 44 ms p95 |
| Alert latency (frame read to alert emitted) | 46.5 ms mean, 48.3 ms p95 |
| Mean detection confidence | 0.715 |
| Spoken alerts emitted | 5 |

Observed failure case: the experimental crossing/pothole heuristics produced false positives on the paving in this photo.
Precision/recall: not measured (needs your annotated road videos, see `tools/evaluate.py`).
