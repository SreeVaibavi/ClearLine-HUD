"""Precision / recall from YOUR ground truth. Usage: python tools/evaluate.py ground_truth.json benchmark_results.json [--tol 1.0]
ground_truth.json: {"events":[{"code":"ped_risk","start":2.0,"end":4.5}, ...]}  (times in video seconds, annotated by a human)
Matching: a predicted event is a TP if a ground-truth interval of the same code overlaps [t-tol, t+tol]; a ground-truth interval is detected if any prediction matches it."""
import sys, json, argparse
from collections import defaultdict
ap = argparse.ArgumentParser(); ap.add_argument("gt"); ap.add_argument("pred"); ap.add_argument("--tol", type=float, default=1.0)
a = ap.parse_args()
gt = json.load(open(a.gt))["events"]; pred = json.load(open(a.pred))["event_log"]
codes = sorted({g["code"] for g in gt} | {p["code"] for p in pred})
print(f'{"code":<18}{"GT":>4}{"PRED":>6}{"TP":>4}{"FP":>4}{"FN":>4}{"precision":>11}{"recall":>8}')
tot = defaultdict(int)
for c in codes:
    G = [g for g in gt if g["code"] == c]; P = [p for p in pred if p["code"] == c]
    tp_p = sum(any(g["start"] - a.tol <= p["t"] <= g["end"] + a.tol for g in G) for p in P)
    hit_g = sum(any(g["start"] - a.tol <= p["t"] <= g["end"] + a.tol for p in P) for g in G)
    fp, fn = len(P) - tp_p, len(G) - hit_g
    pr = tp_p / len(P) if P else float("nan"); rc = hit_g / len(G) if G else float("nan")
    print(f"{c:<18}{len(G):>4}{len(P):>6}{hit_g:>4}{fp:>4}{fn:>4}{pr:>11.2f}{rc:>8.2f}")
    tot["P"] += len(P); tot["tp_p"] += tp_p; tot["G"] += len(G); tot["hit"] += hit_g
print(f'OVERALL precision={tot["tp_p"]/max(tot["P"],1):.2f} recall={tot["hit"]/max(tot["G"],1):.2f} (event-level, tolerance {a.tol}s)')
