"""Saqlash: obunachilar, signallar, natijalar/statistika.

Asosiy saqlash — Neon Postgres (DATABASE_URL). Jadval: kv(name, data jsonb).
DATABASE_URL berilmasa — zaxira sifatida JSON fayllar (Render'da qayta ishga tushganda o'chadi!).
O'qish xotira keshidan, yozish — keshga + bazaga (write-through).
"""
import copy
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

import config as C

log = logging.getLogger("forex-amd.store")
_lock = threading.RLock()
_cache = {}
_db_ready = False
DEFAULT_CHAT = {"on": True, "tiers": ["15m", "1h", "4h"]}


# ---------------- Past daraja: Neon yoki fayl ----------------
def _connect():
    import psycopg2
    return psycopg2.connect(C.DATABASE_URL, connect_timeout=15)


def _db_init():
    global _db_ready
    if _db_ready:
        return
    with _connect() as cx, cx.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS kv (name text PRIMARY KEY, "
                    "data jsonb NOT NULL, updated timestamptz NOT NULL DEFAULT now())")
    _db_ready = True


def _db_get(name):
    """Qaytaradi (topildi, qiymat). Xato bo'lsa 3 marta urinadi, keyin istisno ko'taradi —
    shunda bo'sh qiymat bilan bazani ustidan yozib yubormaymiz."""
    last = None
    for attempt in range(3):
        try:
            _db_init()
            with _connect() as cx, cx.cursor() as cur:
                cur.execute("SELECT data FROM kv WHERE name = %s", (name,))
                row = cur.fetchone()
            return (True, row[0]) if row else (False, None)
        except Exception as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Neon o'qish xatosi: {last}")


def _db_put(name, obj):
    _db_init()
    with _connect() as cx, cx.cursor() as cur:
        cur.execute("INSERT INTO kv (name, data, updated) VALUES (%s, %s::jsonb, now()) "
                    "ON CONFLICT (name) DO UPDATE SET data = EXCLUDED.data, updated = now()",
                    (name, json.dumps(obj, ensure_ascii=False)))


def _p(name):
    os.makedirs(C.DATA_DIR, exist_ok=True)
    return os.path.join(C.DATA_DIR, name)


def _file_get(name):
    try:
        with open(_p(name), encoding="utf-8") as f:
            return True, json.load(f)
    except Exception:
        return False, None


def _file_put(name, obj):
    tmp = _p(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, _p(name))


def _load(name, default):
    with _lock:
        if name not in _cache:
            found, obj = _db_get(name) if C.DATABASE_URL else _file_get(name)
            _cache[name] = obj if found else copy.deepcopy(default)
        return copy.deepcopy(_cache[name])


def _save(name, obj):
    with _lock:
        _cache[name] = copy.deepcopy(obj)
        if C.DATABASE_URL:
            try:
                _db_put(name, obj)
            except Exception as e:      # keyingi saqlashda butun obyekt qayta yoziladi — o'zi tiklanadi
                log.warning("Neon yozish xatosi (%s): %s", name, e)
        else:
            _file_put(name, obj)


def backend() -> str:
    return "Neon (Postgres)" if C.DATABASE_URL else "fayl (vaqtinchalik!)"


def init():
    """Ishga tushganda: ulanishni tekshiradi va ma'lumotlarni keshga yuklaydi."""
    for n, d in (("chats.json", {}), ("signals.json", [])):
        _load(n, d)
    log.info("Saqlash: %s", backend())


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
def sid(key: str) -> str:
    """Mini App havolasi uchun qisqa identifikator."""
    import hashlib
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def get_signal(signal_id: str):
    with _lock:
        for s in _load("signals.json", []):
            if sid(s["key"]) == signal_id:
                return s
    return None


def is_seen(key):
    with _lock:
        return any(s["key"] == key for s in _load("signals.json", []))


def active_signals():
    """Hali yopilmagan (kutilayotgan yoki ochiq) signallar."""
    with _lock:
        return [s for s in _load("signals.json", []) if s.get("status") in ("pending", "open")]


def _rr(s):
    if s.get("rr"):
        return s["rr"]
    risk = abs(s["entry"] - s["sl"]) or 1e-9
    return [abs(t - s["entry"]) / risk for t in s["tps"]]


def add_signal(sig):
    """Yangi signalni yozadi. Dublikat yoki cooldown bo'lsa — False."""
    import pandas as pd
    with _lock:
        d = _load("signals.json", [])
        if any(s["key"] == sig.key for s in d):
            return False
        cd = pd.Timedelta(minutes=C.TF_MINUTES[sig.tier] * C.COOLDOWN_BARS)
        for s in d[-200:]:
            if s["pair"] == sig.pair and s["tier"] == sig.tier and s["side"] == sig.side:
                if abs(sig.time - pd.Timestamp(s["time"])) < cd:
                    return False
        risk = abs(sig.entry - sig.sl)
        d.append(dict(key=sig.key, pair=sig.pair, tier=sig.tier, side=sig.side, entry=sig.entry,
                      sl=sig.sl, sl_cur=sig.sl, tps=sig.tps, rr=[abs(t - sig.entry) / risk for t in sig.tps],
                      time=sig.time.isoformat(), score=sig.score,
                      etype=sig.entry_type, status="pending" if sig.entry_type == "LIMIT" else "open",
                      max_tp=0, realized=0.0, bars=0, obars=0, proc=None, result=None,
                      created=datetime.now(timezone.utc).isoformat()))
        _save("signals.json", d[-1500:])
        return True


def _close(s, result, realized=None):
    s["status"], s["result"] = "closed", result
    if realized is not None:
        s["realized"] = realized


def evaluate(get_df):
    """Kutilayotgan/ochiq signallarni YANGI yopilgan shamlar bo'yicha yuritadi (holat saqlanadi).

    Qoidalar:
    - LIMIT kirish: narx entry ga tegsa to'ladi; TP1 ga to'lmasdan yetsa — MISSED; ENTRY_VALID shamda to'lmasa — NOFILL.
    - Bir shamda SL va TP ikkalasi ham bo'lsa — SL birinchi hisoblanadi (konservativ).
    - TP1 dan keyin SL break-even (entry) ga o'tadi. Qisman yopish ulushi: C.TP_SPLIT.
    Qaytaradi: [(signal, hodisa)].
    """
    import pandas as pd
    events = []
    with _lock:
        d = _load("signals.json", [])
        changed = False
        for s in d:
            if s.get("status") not in ("pending", "open"):
                continue
            df = get_df(s["pair"], s["tier"])
            if df is None or df.empty:
                continue
            buy = s["side"] == "BUY"
            rr = _rr(s)
            s.setdefault("sl_cur", s["sl"]); s.setdefault("max_tp", 0); s.setdefault("realized", 0.0)
            s.setdefault("bars", 0); s.setdefault("obars", 0)
            start = pd.Timestamp(s.get("proc") or s["time"])
            for ts, r in df[df.index > start].iterrows():
                changed = True
                s["proc"] = ts.isoformat()
                s["bars"] += 1
                hi, lo = float(r["high"]), float(r["low"])
                if s["status"] == "pending":
                    touched = lo <= s["entry"] if buy else hi >= s["entry"]
                    if not touched:
                        if (hi >= s["tps"][0]) if buy else (lo <= s["tps"][0]):
                            _close(s, "MISSED", 0.0); events.append((s, "MISSED")); break
                        if s["bars"] >= C.ENTRY_VALID:
                            _close(s, "NOFILL", 0.0); events.append((s, "NOFILL")); break
                        continue
                    s["status"] = "open"; s["fill"] = ts.isoformat()
                    events.append((s, "FILL"))
                s["obars"] += 1
                stop = s["sl_cur"]
                if (lo <= stop) if buy else (hi >= stop):
                    if s["max_tp"] == 0:
                        _close(s, "SL", -1.0); events.append((s, "SL"))
                    else:
                        _close(s, f"TP{s['max_tp']}"); events.append((s, f"TP{s['max_tp']}+BE"))
                    break
                for k in range(s["max_tp"], 3):
                    if (hi >= s["tps"][k]) if buy else (lo <= s["tps"][k]):
                        s["max_tp"] = k + 1
                        s["realized"] += C.TP_SPLIT[k] * rr[k]
                        if k == 0:
                            s["sl_cur"] = s["entry"]
                        events.append((s, f"TP{k + 1}"))
                    else:
                        break
                if s["max_tp"] == 3:
                    _close(s, "TP3"); break
                if s["obars"] >= C.EXPIRE_CANDLES:
                    _close(s, f"TP{s['max_tp']}" if s["max_tp"] else "EXP"); events.append((s, "EXP"))
                    break
        if changed:
            _save("signals.json", d)
    return events


def stats():
    with _lock:
        d = _load("signals.json", [])
    out = {"open": sum(1 for s in d if s.get("status") == "open"),
           "pending": sum(1 for s in d if s.get("status") == "pending"),
           "tiers": {}, "total": {}}

    def agg(rows):
        wins = sum(1 for s in rows if (s.get("result") or "").startswith("TP"))
        loss = sum(1 for s in rows if s.get("result") == "SL")
        r_sum = sum(s.get("realized", 0.0) for s in rows if s.get("result") == "SL" or (s.get("result") or "").startswith("TP"))
        done = wins + loss
        return dict(wins=wins, loss=loss, rate=(wins / done * 100 if done else 0), r=r_sum,
                    avg=(r_sum / done if done else 0),
                    exp=sum(1 for s in rows if s.get("result") == "EXP"),
                    skipped=sum(1 for s in rows if s.get("result") in ("NOFILL", "MISSED")))
    closed = [s for s in d if s.get("status") == "closed"]
    out["total"] = agg(closed)
    for t in C.TIERS:
        out["tiers"][t] = agg([s for s in closed if s["tier"] == t])
    return out
