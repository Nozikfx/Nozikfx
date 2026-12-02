"""Jonli grafik uchun so'nggi shamlar (hosil bo'layotgan sham bilan). Qisqa kesh (LIVE_TTL)."""
import threading
import time

import pandas as pd

import config as C
from core import data, exness

_cache = {}
_locks = {}
_g = threading.Lock()
BARS = 200
TF_MIN = {"15m": 15, "1h": 60, "4h": 240}


def _fetch(pair: str, tier: str) -> pd.DataFrame:
    iv = "1h" if tier == "4h" else tier                       # 4h — 1h dan yig'iladi
    span = int(BARS * (240 if tier == "4h" else TF_MIN[tier]) * 1.5)
    df = pd.DataFrame()
    if exness.configured():
        try:
            df = exness.candles(pair, iv, span_minutes=span)
        except Exception:
            df = pd.DataFrame()
    if df.empty:
        try:
            df = data._download_yf(pair, iv)                  # yfinance: hosil bo'layotgan shamni ham beradi
        except Exception:
            df = pd.DataFrame()
    if df.empty:
        return data.get(pair, tier)                           # oxirgi chora: yopilgan shamlar keshi
    if tier == "4h":
        df = df.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return df.tail(BARS)


def recent(pair: str, tier: str) -> pd.DataFrame:
    key = (pair, tier)
    with _g:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        hit = _cache.get(key)
        ttl = C.LIVE_TTL if exness.configured() else max(C.LIVE_TTL, 45)   # yfinance'ni ko'p qiynamaymiz
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        df = _fetch(pair, tier)
        if not df.empty:
            _cache[key] = (time.time(), df)
            return df
        return hit[1] if hit else df
