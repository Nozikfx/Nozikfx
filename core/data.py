"""Forex ma'lumotlari (yfinance, kalitsiz). 4h — 1h dan yig'iladi."""
import threading
import time
from datetime import timedelta

import pandas as pd

TF_DELTA = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1),
            "4h": timedelta(hours=4), "1d": timedelta(days=1)}
BASE = {"15m": "15m", "1h": "1h", "4h": "1h", "1d": "1d"}
PERIOD = {"15m": "30d", "1h": "60d", "1d": "1y"}
STEP = {"15m": 900, "1h": 3600, "1d": 86400}   # sham davomiyligi (soniya)
RETRY = 20        # kutilgan sham hali kelmagan bo'lsa, qayta so'rash oralig'i (soniya)
STATS = {"ok": 0, "empty": 0}


def _expected_open(interval: str) -> int:
    """Hozir yopilgan oxirgi shamning ochilish vaqti (unix)."""
    st = STEP[interval]
    return int(time.time() // st) * st - st


def _fresh(hit, interval: str) -> bool:
    """Keshdagi ma'lumot yangimi? Yangi sham yopilgach birinchi so'rovdayoq yangilanadi."""
    if not hit or hit[1].empty:
        return False
    age = time.time() - hit[0]
    if interval == "1d":
        return age < 600
    opens = [int(t.timestamp()) for t in hit[1].index[-3:]]
    if _expected_open(interval) in opens:
        return True                                   # kutilgan sham bor — kesh to'g'ri
    if time.time() - opens[-1] > 3 * STEP[interval]:
        return age < 300                              # bozor yopiq — tez-tez so'ramaymiz
    return age < RETRY                                # sham hali kelmadi — tez qayta urinamiz


_cache = {}
_lock = threading.Lock()


def _download(pair: str, interval: str) -> pd.DataFrame:
    import yfinance as yf
    df = yf.Ticker(f"{pair}=X").history(period=PERIOD[interval], interval=interval,
                                         auto_adjust=False)
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
    idx = df.index
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df.index = idx
    df = df[(df["high"] > df["low"])]
    return df


def _raw(pair: str, interval: str) -> pd.DataFrame:
    key = (pair, interval)
    with _lock:
        hit = _cache.get(key)
        if _fresh(hit, interval):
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


# ---------------- Jonli grafik uchun (yopilmagan shamni ham beradi) ----------------
LIVE_TTL = 10
_live = {}


def live(pair: str, tf: str, n: int = 300) -> pd.DataFrame:
    key = (pair, tf)
    with _lock:
        hit = _live.get(key)
        if hit and time.time() - hit[0] < LIVE_TTL:
            return hit[1]
    try:
        df = _download(pair, BASE[tf])
        if tf == "4h" and not df.empty:
            df = df.resample("4h").agg({"open": "first", "high": "max",
                                        "low": "min", "close": "last"}).dropna()
        df = df.tail(n)
    except Exception:
        df = pd.DataFrame()
    with _lock:
        if df.empty and hit:
            return hit[1]
        _live[key] = (time.time(), df)
    return df
