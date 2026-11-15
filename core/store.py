"""Oddiy JSON saqlash: obunachilar, signallar, natijalar/statistika."""
import json
import os
import threading
from datetime import datetime, timezone

import config as C

_lock = threading.RLock()
DEFAULT_CHAT = {"on": True, "tiers": ["15m", "1h", "4h"]}


def _p(name):
    os.makedirs(C.DATA_DIR, exist_ok=True)
    return os.path.join(C.DATA_DIR, name)


def _load(name, default):
    try:
        with open(_p(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(name, obj):
    tmp = _p(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, _p(name))


# ---------------- Chatlar ----------------
def get_chat(cid):
    with _lock:
        return {**DEFAULT_CHAT, **_load("chats.json", {}).get(str(cid), {})}


def set_chat(cid, **kw):
    with _lock:
        d = _load("chats.json", {})
        cur = {**DEFAULT_CHAT, **d.get(str(cid), {})}
        cur.update(kw)
        d[str(cid)] = cur
        _save("chats.json", d)
        return cur


def active_chats():
    with _lock:
        return {int(k): {**DEFAULT_CHAT, **v} for k, v in _load("chats.json", {}).items() if v.get("on", True)}


# ---------------- Signallar ----------------
def is_seen(key):
    with _lock:
        return any(s["key"] == key for s in _load("signals.json", []))


def add_signal(sig):
    with _lock:
        d = _load("signals.json", [])
        if any(s["key"] == sig.key for s in d):
            return False
        d.append(dict(key=sig.key, pair=sig.pair, tier=sig.tier, side=sig.side, entry=sig.entry,
                      sl=sig.sl, tps=sig.tps, time=sig.time.isoformat(), score=sig.score,
                      status="open", max_tp=0, result=None))
        _save("signals.json", d[-1500:])
        return True


def evaluate(get_df):
    """Ochiq signallarni tekshiradi. Qaytaradi: [(signal, hodisa_matni)]"""
    import pandas as pd
    events = []
    with _lock:
        d = _load("signals.json", [])
        changed = False
        for s in d:
            if s["status"] != "open":
                continue
            df = get_df(s["pair"], s["tier"])
            if df is None or df.empty:
                continue
            t0 = pd.Timestamp(s["time"])
            after = df[df.index > t0]
            buy = s["side"] == "BUY"
            for n, (ts, r) in enumerate(after.iterrows(), 1):
                hit_sl = r["low"] <= s["sl"] if buy else r["high"] >= s["sl"]
                if hit_sl:
                    s["status"], s["result"] = "closed", (f"TP{s['max_tp']}" if s["max_tp"] else "SL")
                    events.append((s, "SL" if not s["max_tp"] else f"TP{s['max_tp']}+SL"))
                    changed = True
                    break
                top = s["max_tp"]
                for k in range(top, 3):
                    tp = s["tps"][k]
                    if (r["high"] >= tp) if buy else (r["low"] <= tp):
                        s["max_tp"] = k + 1
                        events.append((s, f"TP{k + 1}"))
                        changed = True
                if s["max_tp"] == 3:
                    s["status"], s["result"] = "closed", "TP3"
                    break
                if n >= 60:
                    s["status"], s["result"] = "closed", (f"TP{s['max_tp']}" if s["max_tp"] else "EXP")
                    changed = True
                    break
        if changed:
            _save("signals.json", d)
    return events


def stats():
    with _lock:
        d = _load("signals.json", [])
    out = {"open": sum(1 for s in d if s["status"] == "open"), "tiers": {}, "total": {}}

    def agg(rows):
        wins = sum(1 for s in rows if (s["result"] or "").startswith("TP"))
        loss = sum(1 for s in rows if s["result"] == "SL")
        r_sum = sum(C.TP_R[int(s["result"][2]) - 1] if (s["result"] or "").startswith("TP") else -1.0
                    for s in rows if s["result"] in ("SL", "TP1", "TP2", "TP3"))
        done = wins + loss
        return dict(wins=wins, loss=loss, rate=(wins / done * 100 if done else 0), r=r_sum,
                    exp=sum(1 for s in rows if s["result"] == "EXP"))
    closed = [s for s in d if s["status"] == "closed"]
    out["total"] = agg(closed)
    for t in C.TIERS:
        out["tiers"][t] = agg([s for s in closed if s["tier"] == t])
    return out
