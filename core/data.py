"""Forex ma'lumotlari: faqat Exness API. 4h — 1h dan yig'iladi."""
import logging
import threading
import time
from datetime import timedelta

import pandas as pd

import config as C
from core import exness

TF_DELTA = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1),
            "4h": timedelta(hours=4), "1d": timedelta(days=1)}
BASE = {"15m": "15m", "1h": "1h", "4h": "1h", "1d": "1d"}
STEP = {"15m": 900, "1h": 3600, "1d": 86400}   # sham davomiyligi (soniya)
LAG = 45   # sham yopilgach broker yangilashi uchun kutish (soniya)
STATS = {"ok": 0, "empty": 0, "exn_ok": 0, "exn_err": 0}
log = logging.getLogger("forex-amd.data")


def source_name() -> str:
    return "Exness API" if exness.configured() else "Exness API (sozlanmagan!)"


def _bucket(ts: float, interval: str) -> int:
    """Kesh kaliti: sham davri raqami (yangi sham yopilgach LAG soniyadan keyin almashadi)."""
    return int((ts - LAG) // STEP.get(interval, 900))


_cache = {}
_lock = threading.Lock()
_key_locks = {}


def _download_exness(pair: str, interval: str) -> pd.DataFrame:
    try:
        df = exness.candles(pair, interval)
    except exness.ExnessError:
        if interval != "1d":
            raise
        h1 = exness.candles(pair, "1h")          # D1 qo'llanmasa — kunlikni H1 dan yig'amiz
        if h1.empty:
            return h1
        return h1.resample("1D").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return df


def _download(pair: str, interval: str) -> pd.DataFrame:
    if not exness.configured():
        return pd.DataFrame()
    try:
        df = _download_exness(pair, interval)
        if not df.empty:
            STATS["exn_ok"] += 1
            return df
        STATS["exn_err"] += 1
    except exness.ExnessError as e:
        STATS["exn_err"] += 1
        if e.status == 429:                 # limit: jim, eski keshdan foydalanamiz (pauza exness.py da)
            return pd.DataFrame()
        if e.status in (401, 403):
            log.error("Exness %s: kalit/ruxsat xatosi (%s)", e.status, (e.body or "")[:160])
        else:
            log.warning("Exness %s %s: %s %s", pair, interval, e, (e.body or "")[:400])
    except Exception as e:
        STATS["exn_err"] += 1
        log.warning("Exness %s %s: %s", pair, interval, e)
    return pd.DataFrame()


def _raw(pair: str, interval: str) -> pd.DataFrame:
    key = (pair, interval)
    with _lock:
        klock = _key_locks.setdefault(key, threading.Lock())
    with klock:            # bir xil kalitni parallel oqimlar ikki marta yuklamasin
        with _lock:
            hit = _cache.get(key)
            if hit and not hit[1].empty and _bucket(hit[0], interval) == _bucket(time.time(), interval):
                return hit[1]
        try:
            df = _download(pair, interval)
        except Exception:
            df = pd.DataFrame()
        with _lock:
            if df.empty:
                STATS["empty"] += 1
                if hit:                 # xato (429 va h.k.) bo'lsa eski keshni ishlatamiz
                    return hit[1]
            else:
                STATS["ok"] += 1
            _cache[key] = (time.time(), df)
        return df


def _drop_unclosed(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    if df.empty:
        return df
    now = pd.Timestamp.now(tz="UTC")
    while len(df) and df.index[-1] + TF_DELTA[tf] > now:
        df = df.iloc[:-1]
    return df


def get(pair: str, tf: str) -> pd.DataFrame:
    """Faqat YOPILGAN shamlar qaytadi."""
    raw = _raw(pair, BASE[tf])
    if raw.empty:
        return raw
    if tf == "4h":
        raw = raw.resample("4h").agg({"open": "first", "high": "max",
                                      "low": "min", "close": "last"}).dropna()
    return _drop_unclosed(raw, tf)
