from collections import deque


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


class Track:
    def __init__(self, tid, det, t):
        self.id = tid
        self.label = det["label"]
        self.group = det["group"]
        self.bbox = det["bbox"]
        self.conf = det["conf"]
        self.age = 1
        self.missed = 0
        self.hist = deque(maxlen=40)       # (t, dist_m)
        self.pos_hist = deque(maxlen=40)   # (t, cx_px, cy_px, w_px, h_px)
        self.last_t = t
        self._record_pos(t)

    def _record_pos(self, t):
        x1, y1, x2, y2 = self.bbox
        self.pos_hist.append((t, (x1 + x2) / 2.0, (y1 + y2) / 2.0, max(1.0, x2 - x1), max(1.0, y2 - y1)))

    def update(self, det, t):
        a = 0.6
        self.bbox = [a * n + (1 - a) * o for n, o in zip(det["bbox"], self.bbox)]
        self.conf = max(det["conf"], self.conf * 0.9)
        self.age += 1
        self.missed = 0
        self.last_t = t
        self._record_pos(t)


class Tracker:
    def __init__(self, max_missed=6, min_iou=0.15):
        self.tracks = {}
        self.next_id = 1
        self.max_missed = max_missed
        self.min_iou = min_iou

    def update(self, dets, t):
        unmatched = list(range(len(dets)))
        pairs = []
        for tid, tr in self.tracks.items():
            for di in unmatched:
                d = dets[di]
                if d["group"] != tr.group:
                    continue
                s = iou(tr.bbox, d["bbox"])
                if s >= self.min_iou:
                    pairs.append((s, tid, di))
        pairs.sort(reverse=True)
        used_t, used_d = set(), set()
        for s, tid, di in pairs:
            if tid in used_t or di in used_d:
                continue
            self.tracks[tid].update(dets[di], t)
            dets[di]["track"] = self.tracks[tid]
            used_t.add(tid)
            used_d.add(di)
        for tid, tr in list(self.tracks.items()):
            if tid not in used_t:
                tr.missed += 1
                if tr.missed > self.max_missed:
                    del self.tracks[tid]
        for di, d in enumerate(dets):
            if di not in used_d:
                tr = Track(self.next_id, d, t)
                self.next_id += 1
                self.tracks[tr.id] = tr
                d["track"] = tr
        return dets
