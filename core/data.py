"""Forex ma'lumotlari: OANDA v20 (asosiy, OANDA_TOKEN bo'lsa) va yfinance (zaxira). 4h — 1h dan yig'iladi."""
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from datetime import timedelta

import pandas as pd

import config as C
from core import exness

TF_DELTA = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1),
            "4h": timedelta(hours=4), "1d": timedelta(days=1)}
BASE = {"15m": "15m", "1h": "1h", "4h": "1h", "1d": "1d"}
PERIOD = {"15m": "30d", "1h": "60d", "1d": "1y"}
STEP = {"15m": 900, "1h": 3600, "1d": 86400}   # sham davomiyligi (soniya)
LAG = 45   # sham yopilgach Yahoo yangilashi uchun kutish (soniya)
STATS = {"ok": 0, "empty": 0, "oanda_ok": 0, "oanda_err": 0, "fallback": 0, "exn_ok": 0, "exn_err": 0}
log = logging.getLogger("forex-amd.data")
OANDA_GRAN = {"15m": "M15", "1h": "H1", "1d": "D"}
OANDA_COUNT = {"15m": 1500, "1h": 1500, "1d": 260}
OANDA_HOST = {"practice": "api-fxpractice.oanda.com", "live": "api-fxtrade.oanda.com"}


def source_name() -> str:
    names = []
    if exness.configured():
        names.append("Exness API")
    if C.OANDA_TOKEN:
        names.append(f"OANDA ({C.OANDA_ENV})")
    if not names:
        return "yfinance"
    return " → ".join(names) + (" → yfinance (zaxira)" if C.OANDA_FALLBACK else "")


def _bucket(ts: float, interval: str) -> int:
    """Kesh kaliti: sham davri raqami (yangi sham yopilgach LAG soniyadan keyin almashadi)."""
    return int((ts - LAG) // STEP.get(interval, 900))


_cache = {}
_lock = threading.Lock()
_key_locks = {}


def _download_oanda(pair: str, interval: str) -> pd.DataFrame:
    """OANDA v20: GET /v3/instruments/{EUR_USD}/candles (mid narx, faqat YOPILGAN shamlar)."""
    host = OANDA_HOST.get(C.OANDA_ENV, OANDA_HOST["practice"])
    url = (f"https://{host}/v3/instruments/{pair[:3]}_{pair[3:]}/candles"
           f"?granularity={OANDA_GRAN[interval]}&count={OANDA_COUNT[interval]}&price=M&smooth=false")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {C.OANDA_TOKEN}",
                                               "Accept-Datetime-Format": "RFC3339"})
    with urllib.request.urlopen(req, timeout=20) as r:
        payload = json.loads(r.read().decode("utf-8"))
    rows = [(c["time"], float(c["mid"]["o"]), float(c["mid"]["h"]), float(c["mid"]["l"]), float(c["mid"]["c"]))
            for c in payload.get("candles", []) if c.get("complete") and "mid" in c]
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close"])
    df.index = pd.to_datetime(df.pop("time"), utc=True)
    df = df[df["high"] > df["low"]]
    return df


def _download_yf(pair: str, interval: str) -> pd.DataFrame:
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
    if exness.configured():
        try:
            df = _download_exness(pair, interval)
            if not df.empty:
                STATS["exn_ok"] += 1
                return df
            STATS["exn_err"] += 1
        except exness.ExnessError as e:
            STATS["exn_err"] += 1
            if e.status in (401, 403):
                log.error("Exness %s: kalit/ruxsat xatosi (%s)", e.status, (e.body or "")[:160])
            else:
                log.warning("Exness %s %s: %s %s", pair, interval, e, (e.body or "")[:400])
        except Exception as e:
            STATS["exn_err"] += 1
            log.warning("Exness %s %s: %s", pair, interval, e)
        if not (C.OANDA_TOKEN or C.OANDA_FALLBACK):
            return pd.DataFrame()
        STATS["fallback"] += 1
    if C.OANDA_TOKEN:
        try:
            df = _download_oanda(pair, interval)
            if not df.empty:
                STATS["oanda_ok"] += 1
                return df
            STATS["oanda_err"] += 1
        except urllib.error.HTTPError as e:
            STATS["oanda_err"] += 1
            log.warning("OANDA %s %s: HTTP %s", pair, interval, e.code)
        except Exception as e:
            STATS["oanda_err"] += 1
            log.warning("OANDA %s %s: %s", pair, interval, e)
        if not C.OANDA_FALLBACK:
            return pd.DataFrame()
        STATS["fallback"] += 1
    return _download_yf(pair, interval)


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
