"""Yuqori ta'sirli iqtisodiy yangiliklar filtri (ForexFactory haftalik kalendari, bepul JSON).

Manba: https://nfs.faireconomy.media/ff_calendar_thisweek.json  (kalitsiz).
Xato bo'lsa filtr "ochiq" qoladi (signal bloklanmaydi) — lekin logga yoziladi.
"""
import json
import logging
import threading
import time
import urllib.request

import pandas as pd

import config as C

log = logging.getLogger("forex-amd.news")
URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
_lock = threading.Lock()
_state = {"ts": 0.0, "events": [], "ok": False}
TTL = 3600


def parse(raw) -> list:
    """[(Timestamp UTC, valyuta, sarlavha)] — faqat High impact."""
    out = []
    for e in raw or []:
        try:
            if str(e.get("impact", "")).lower() != "high":
                continue
            ts = pd.Timestamp(e["date"])
            ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
            out.append((ts, str(e.get("country", "")).upper(), str(e.get("title", ""))))
        except Exception:
            continue
    return out


def _refresh():
    with _lock:
        if time.time() - _state["ts"] < TTL and _state["ok"]:
            return
        if time.time() - _state["ts"] < 120:       # xatodan keyin 2 daqiqa kutamiz
            return
        _state["ts"] = time.time()
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = json.loads(r.read().decode("utf-8"))
            _state["events"], _state["ok"] = parse(raw), True
            log.info("Yangiliklar yuklandi: %s ta yuqori ta'sirli hodisa", len(_state["events"]))
        except Exception as e:
            _state["ok"] = False
            log.warning("Yangiliklar yuklanmadi (filtr vaqtincha o'chiq): %s", e)


def blocked(pair: str, now=None):
    """(True, 'USD · Non-Farm Payrolls') agar shu juftlik valyutalaridan biriga yaqin yangilik bo'lsa."""
    if not C.NEWS_FILTER:
        return False, ""
    _refresh()
    now = now or pd.Timestamp.now(tz="UTC")
    ccy = {pair[:3], pair[3:]}
    for ts, cur, title in _state["events"]:
        if cur in ccy and ts - pd.Timedelta(minutes=C.NEWS_BEFORE_MIN) <= now <= ts + pd.Timedelta(minutes=C.NEWS_AFTER_MIN):
            return True, f"{cur} · {title}"
    return False, ""
