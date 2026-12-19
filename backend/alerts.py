import time
from collections import deque
from . import messages, db


class AlertManager:
    def __init__(self):
        self.last = {}
        self.last_emit_t = 0.0
        self.last_emit_pri = 0
        self.log = deque(maxlen=80)
        self.n = 0

    def process(self, events, t_capture, cfg):
        now = time.time()
        cd = cfg.get("cooldown_s", {})
        cand = []
        for e in events:
            if not e.get("speak", True):
                continue
            pri = int(e.get("priority", 1))
            cooldown = float(cd.get(str(pri), cd.get("1", 10.0)))
            prev = self.last.get(e["key"])
            if prev and now - prev[0] < cooldown and pri <= prev[1]:
                continue
            cand.append(e)
        if not cand:
            return []
        cand.sort(key=lambda e: (-e["priority"], -e["level"]))
        e = cand[0]
        # Emergency priority 5 always bypasses the 1-second inter-alert gate
        if e["priority"] < 5 and now - self.last_emit_t < 1.0 and e["priority"] <= self.last_emit_pri:
            return []
        self.last[e["key"]] = (now, e["priority"])
        self.last_emit_t, self.last_emit_pri = now, e["priority"]
        self.n += 1
        lang = cfg.get("lang", "en")
        a = {
            "id": self.n,
            "ts": now,
            "code": e["code"],
            "zone": e["zone"],
            "priority": e["priority"],
            "level": e["level"],
            "text": messages.text(e["code"], lang),
            "en_fallback": messages.text(e["code"], "en"),
            "lang": messages.tag(lang),
            "lang_code": lang,
            "latency_ms": round((now - t_capture) * 1000, 1),
            "conf": e.get("conf"),
            "stage": e.get("stage"),
        }
        self.log.appendleft(a)
        db.add_alert(a)
        return [a]

    def emit_direct(self, code, zone, priority, level, cfg, conf=1.0, source="SYSTEM"):
        """Immediately emit a high-priority system/emergency alert without suppressing it."""
        now = time.time()
        self.n += 1
        lang = cfg.get("lang", "en")
        a = {
            "id": self.n,
            "ts": now,
            "code": code,
            "zone": zone,
            "priority": priority,
            "level": level,
            "text": messages.text(code, lang),
            "en_fallback": messages.text(code, "en"),
            "lang": messages.tag(lang),
            "lang_code": lang,
            "latency_ms": 0.0,
            "conf": conf,
            "source": source,
            "stage": "EMERGENCY" if priority >= 5 else "HIGH_PRIORITY_WARNING",
        }
        self.last[f"{code}:{zone}"] = (now, priority)
        self.last_emit_t, self.last_emit_pri = now, priority
        self.log.appendleft(a)
        db.add_alert(a)
        return a
