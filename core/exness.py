"""Exness Trading API — faqat O'QISH (shamlar). Imzo: Ed25519, EXN-* sarlavhalari (rasmiy hujjat bo'yicha).

Oqim: Gateway (EXN_DISCOVERY_BASE_URL) -> GET /v1/trading/access-point?account_id=ID -> Access Point ->
      GET /v1/market-data/accounts/{id}/candles?instrument=..&timeframe=..&from=..&to=..
Hisob kalitiga faqat "Trading → Read-only" ruxsati kerak.
"""
import base64
import hashlib
import json
import os
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

import config as C

log = logging.getLogger("forex-amd.exness")
TF = {"15m": "M15", "1h": "H1", "1d": "D1"}
TF_MIN = {"15m": 15, "1h": 60, "1d": 1440}
SPAN_DAYS = {"15m": 14, "1h": 45, "1d": 400}       # so'ralayotgan oraliq (cheklov bo'lsa sahifalab olinadi)
UA = "Mozilla/5.0 (ForexAMD-bot)"
_lock = threading.Lock()
_state = {"key": None, "ap": None, "ap_ts": 0.0, "last_req": 0.0}
AP_TTL = 6 * 3600


class ExnessError(Exception):
    def __init__(self, msg, status=None, body=""):
        super().__init__(msg)
        self.status, self.body = status, body


def configured() -> bool:
    return bool(C.EXN_API_KEY and C.EXN_PRIVATE_KEY and C.EXN_ACCOUNT_ID)


# ---------------- Imzo ----------------
def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def load_key():
    """Ed25519 yashirin kalit: PEM (PKCS#8), 128/64 belgili hex (seed birinchi 32 bayt) yoki base64 seed."""
    if _state["key"] is not None:
        return _state["key"]
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    raw = C.EXN_PRIVATE_KEY.replace("\\n", "\n").strip()
    if "BEGIN" in raw:
        key = serialization.load_pem_private_key(raw.encode(), password=None)
    else:
        txt = raw.replace(" ", "")
        try:
            b = bytes.fromhex(txt)
        except ValueError:
            pad = "=" * (-len(txt) % 4)
            b = base64.urlsafe_b64decode(txt + pad) if ("-" in txt or "_" in txt) else base64.b64decode(txt + pad)
        if len(b) not in (32, 64):
            raise ExnessError(f"EXN_PRIVATE_KEY uzunligi noto'g'ri ({len(b)} bayt; 32 yoki 64 kutilgan)")
        key = Ed25519PrivateKey.from_private_bytes(b[:32])
        if len(b) == 64:      # ikkinchi yarmi — ommaviy kalit bo'lishi kerak
            pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            if pub != b[32:]:
                log.warning("EXN_PRIVATE_KEY: 64 baytning ikkinchi yarmi ommaviy kalitga mos emas — kalit formatini tekshiring")
    _state["key"] = key
    return key


def signed_headers(method: str, path_with_query: str, body: bytes = b"", idem: str = "") -> dict:
    ts = int(time.time() * 1000)
    payload = {"api_key": C.EXN_API_KEY, "idempotency_key": idem, "timestamp": ts, "sign_version": 1,
               "method": method.upper(), "path": path_with_query,
               "body_hash": _b64u(hashlib.sha256(body).digest())}
    pb = json.dumps(payload, separators=(",", ":")).encode()
    sig = load_key().sign(pb)
    return {"EXN-API-KEY": C.EXN_API_KEY, "EXN-IDEMPOTENCY-KEY": idem, "EXN-TIMESTAMP": str(ts),
            "EXN-SIGN-VERSION": "1", "EXN-DATA": _b64u(pb), "EXN-SIGN": _b64u(sig)}


# ---------------- HTTP ----------------
_req_times = []


def _throttle():
    """Ikki cheklov: so'rovlar orasidagi minimal pauza + siljuvchi 60 soniyalik oyna (EXN_MAX_RPM)."""
    max_rpm = int(getattr(C, "EXN_MAX_RPM", 40))
    with _lock:
        wait = C.EXN_MIN_INTERVAL - (time.time() - _state["last_req"])
        if wait > 0:
            time.sleep(wait)
        now = time.time()
        while _req_times and now - _req_times[0] > 60:
            _req_times.pop(0)
        if len(_req_times) >= max_rpm:
            time.sleep(max(0.0, 60 - (now - _req_times[0]) + 0.2))
            now = time.time()
            while _req_times and now - _req_times[0] > 60:
                _req_times.pop(0)
        _req_times.append(now)
        _state["last_req"] = now


def _retry_after(e, body: str) -> float:
    """429 javobidan kutish vaqti (soniya): Retry-After sarlavhasi yoki tanadagi retry_after (ISO)."""
    try:
        return float(e.headers.get("Retry-After"))
    except Exception:
        pass
    try:
        ra = json.loads(body).get("retry_after")
        if ra:
            return max(0.0, (pd.Timestamp(ra).tz_convert("UTC") - pd.Timestamp.now(tz="UTC")).total_seconds())
    except Exception:
        pass
    return 0.0


def _get(base: str, path: str, params: dict | None = None):
    """Imzolangan GET. 429 bo'lsa DARHOL qayta urinmaymiz: global cooldown (kutish eksponensial o'sadi)."""
    qs = urllib.parse.urlencode(params or {}, quote_via=urllib.parse.quote)
    full = path + ("?" + qs if qs else "")
    left = _state.get("rl_until", 0) - time.time()
    if left > 0:
        raise ExnessError(f"Rate limit cooldown ({left:.0f}s)", 429)
    _throttle()
    headers = {**signed_headers("GET", full), "Accept": "application/json", "User-Agent": UA}
    req = urllib.request.Request(base + full, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            _state["rl_hits"] = 0
            return json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            pass
        if e.code == 429:
            _state["rl_hits"] = min(_state.get("rl_hits", 0) + 1, 6)
            wait = max(_retry_after(e, body), 20 * 2 ** (_state["rl_hits"] - 1))   # 20s, 40s, 80s, 120s (maks)
            wait = min(wait, 120)
            _state["rl_until"] = time.time() + wait
            log.warning("Exness 429: %.0f soniya pauza (kod %s)", wait, body[:60])
        raise ExnessError(f"HTTP {e.code} {path}", e.code, body)
    except urllib.error.URLError as e:
        raise ExnessError(f"Ulanish xatosi {base}: {e.reason}")


def _find_url(obj):
    """Discovery javobidan Access Point manzilini topadi (maydon nomi hujjatda aniq ko'rinmagani uchun moslashuvchan)."""
    if isinstance(obj, str) and (obj.startswith("http") or ("." in obj and " " not in obj and len(obj) < 200)):
        return obj
    if isinstance(obj, dict):
        for k in ("access_point", "accessPoint", "access_point_url", "url", "base_url", "host", "endpoint", "rest"):
            if k in obj:
                u = _find_url(obj[k])
                if u:
                    return u
        for v in obj.values():
            u = _find_url(v)
            if u:
                return u
    return None


_ap_lock = threading.Lock()


def access_point(force: bool = False) -> str:
    """Discovery BITTA oqim orqali, 6 soat keshlanadi. 429 bo'lsa cooldown davomida so'rov yuborilmaydi."""
    if C.EXN_ACCESS_POINT:
        return C.EXN_ACCESS_POINT
    with _ap_lock:                      # parallel skan oqimlari discovery'ni bir vaqtda urmasin
        fresh = _state["ap"] and time.time() - _state["ap_ts"] < AP_TTL
        if fresh and (not force or time.time() - _state["ap_ts"] < 120):
            return _state["ap"]
        wait = _state.get("ap_block", 0) - time.time()
        if wait > 0:
            if _state["ap"]:
                return _state["ap"]     # eski manzil bilan davom etamiz
            raise ExnessError(f"Discovery cooldown ({wait:.0f}s): AUTH_RATE_LIMIT", 429)
        try:
            resp = _get(C.EXN_DISCOVERY_BASE_URL, "/v1/trading/access-point", {"account_id": C.EXN_ACCOUNT_ID})
        except ExnessError as e:
            if e.status == 429:
                _state["ap_block"] = time.time() + 90
            raise
        url = _find_url(resp)
        if not url:
            raise ExnessError(f"Access Point javobda topilmadi: {json.dumps(resp)[:300]}")
        url = url if url.startswith("http") else "https://" + url
        _state["ap"], _state["ap_ts"] = url.rstrip("/"), time.time()
        log.info("Exness Access Point: %s (shuni EXN_ACCESS_POINT ga qo'ysangiz discovery kerak bo'lmaydi)", _state["ap"])
        return _state["ap"]


def _api(path, params=None):
    """Access Point ustida GET; ulanish/404 xatosida bir marta qayta discovery."""
    try:
        return _get(access_point(), path, params)
    except ExnessError as e:
        if (e.status in (None, 502, 503)) and not C.EXN_ACCESS_POINT:
            return _get(access_point(force=True), path, params)
        raise


# ---------------- Shamlar ----------------
def _num(v):
    return float(v) if v not in (None, "") else None


def _ts(v):
    if isinstance(v, (int, float)):
        return pd.Timestamp(v, unit="ms" if v > 1e11 else "s", tz="UTC")
    t = pd.Timestamp(v)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _ohlc(c: dict):
    """Bitta shamdan (o,h,l,c). Yassi, bid/ask ichma-ich yoki bid_open/ask_open ko'rinishlarini qo'llaydi (mid)."""
    short = ("o", "h", "l", "c")
    long = ("open", "high", "low", "close")
    for names in (long, short):
        if all(n in c for n in names):
            return tuple(_num(c[n]) for n in names)
    sides = []
    for side in ("bid", "ask"):
        sub = c.get(side)
        if isinstance(sub, dict):
            for names in (long, short):
                if all(n in sub for n in names):
                    sides.append(tuple(_num(sub[n]) for n in names)); break
        elif all(f"{side}_{n}" in c for n in long):
            sides.append(tuple(_num(c[f"{side}_{n}"]) for n in long))
    if sides:
        return tuple(sum(x[i] for x in sides) / len(sides) for i in range(4))
    raise ExnessError(f"Sham maydonlari tanilmadi: {list(c)[:12]}")


def parse_candles(resp) -> pd.DataFrame:
    items = resp
    if isinstance(resp, dict):
        items = next((resp[k] for k in ("candles", "data", "items", "result") if isinstance(resp.get(k), list)), None)
        if items is None:
            items = next((v for v in resp.values() if isinstance(v, list)), None)
    if not isinstance(items, list):
        raise ExnessError(f"Shamlar ro'yxati topilmadi: {json.dumps(resp)[:300]}")
    rows = []
    for c in items:
        tk = next((k for k in ("time", "timestamp", "open_time", "start", "t", "ts", "start_time") if k in c), None)
        if tk is None:
            raise ExnessError(f"Sham vaqti maydoni tanilmadi: {list(c)[:12]}")
        o, h, l, cl = _ohlc(c)
        rows.append((_ts(c[tk]), o, h, l, cl))
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close"]).set_index("time").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df[df["high"] > df["low"]]


MAX_CANDLES = int(getattr(C, "EXN_MAX_CANDLES", 500))   # bitta so'rovdagi eng ko'p sham
_hist = {}                                              # (pair, interval) -> to'plangan DataFrame


def _fetch_range(pair: str, interval: str, start: pd.Timestamp, now: pd.Timestamp) -> pd.DataFrame:
    tf_min = TF_MIN[interval]
    chunk = pd.Timedelta(minutes=tf_min * MAX_CANDLES)
    out, cursor = [], start
    while cursor < now and len(out) < 12:
        to = min(cursor + chunk, now)
        params = {"instrument": pair + C.EXN_SYMBOL_SUFFIX, "timeframe": TF[interval],
                  "from": cursor.strftime("%Y-%m-%dT%H:%M:%SZ"), "to": to.strftime("%Y-%m-%dT%H:%M:%SZ")}
        if C.EXN_PRICE_TYPE:
            params["price_type"] = C.EXN_PRICE_TYPE
        part = parse_candles(_api(f"/v1/market-data/accounts/{C.EXN_ACCOUNT_ID}/candles", params))
        if not part.empty:
            out.append(part)
        cursor = to
    if not out:
        return pd.DataFrame()
    df = pd.concat(out).sort_index()
    return df[~df.index.duplicated(keep="last")]


def candles(pair: str, interval: str, span_minutes: int | None = None) -> pd.DataFrame:
    """Birinchi marta to'liq tarix (bo'laklab), keyin FAQAT yangi shamlar (inkremental) — so'rovlar ~20x kam.
    span_minutes berilsa — faqat shu oraliq (jonli grafik uchun)."""
    tf_min = TF_MIN[interval]
    now = pd.Timestamp.now(tz="UTC").floor("min")            # kelajak vaqt YO'Q
    floor = (lambda t: t.floor(f"{tf_min}min")) if tf_min < 1440 else (lambda t: t.floor("D"))
    if span_minutes:
        return _fetch_range(pair, interval, floor(now - pd.Timedelta(minutes=span_minutes)), now)
    key = (pair, interval)
    keep_from = now - pd.Timedelta(days=SPAN_DAYS[interval])
    old = _hist.get(key)
    if old is not None and not old.empty:
        start = floor(old.index[-1] - pd.Timedelta(minutes=2 * tf_min))     # oxirgi 2 sham qayta olinadi (yangilanish)
        new = _fetch_range(pair, interval, start, now)
        df = pd.concat([old, new]) if not new.empty else old
    else:
        df = _fetch_range(pair, interval, floor(keep_from), now)
    if df.empty:
        return df
    df = df.sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df = df[df.index >= keep_from]
    _hist[key] = df
    return df


# ---------------- Diagnostika (/diag) ----------------
def diag() -> str:
    L = []
    if not configured():
        miss = [n for n, v in (("EXN_API_KEY", C.EXN_API_KEY), ("EXN_PRIVATE_KEY", C.EXN_PRIVATE_KEY),
                               ("EXN_ACCOUNT_ID", C.EXN_ACCOUNT_ID)) if not v]
        return "Exness sozlanmagan. Yetishmayapti: " + ", ".join(miss)
    try:
        load_key(); L.append("✅ Yashirin kalit o'qildi")
    except Exception as e:
        return f"❌ Yashirin kalit o'qilmadi: {e}"
    try:
        ap = access_point(force=True)
        L.append(f"✅ Access Point: {ap}")
    except ExnessError as e:
        return "\n".join(L + [f"❌ Discovery xatosi: {e}", (e.body or "")[:300]])
    try:
        acc = _api(f"/v1/configuration/accounts/{C.EXN_ACCOUNT_ID}/account")
        L.append("✅ Hisob: " + json.dumps(acc)[:200])
    except ExnessError as e:
        L.append(f"⚠️ Hisob ma'lumoti: {e} {e.body[:200]}")
    try:
        ins = _api(f"/v1/configuration/accounts/{C.EXN_ACCOUNT_ID}/instruments")
        names = ins if isinstance(ins, list) else next((v for v in ins.values() if isinstance(v, list)), []) if isinstance(ins, dict) else []
        names = [n if isinstance(n, str) else (n.get("name") or n.get("instrument") or "") for n in names]
        want = [p + C.EXN_SYMBOL_SUFFIX for p in C.PAIRS]
        miss = [w for w in want if w not in names]
        L.append(f"✅ Instrumentlar: {len(names)} ta; kerakli {len(want)} dan topilmadi: {len(miss)}"
                 + (f" ({', '.join(miss[:8])})" if miss else ""))
        if miss and names:
            L.append("Misol nomlar: " + ", ".join(names[:6]) + "  (kerak bo'lsa EXN_SYMBOL_SUFFIX qo'ying)")
    except ExnessError as e:
        L.append(f"⚠️ Instrumentlar: {e} {e.body[:150]}")
    try:
        lim = _api(f"/v1/configuration/accounts/{C.EXN_ACCOUNT_ID}/limits")
        L.append("ℹ️ Limitlar: " + json.dumps(lim)[:400])
    except ExnessError as e:
        L.append(f"⚠️ Limitlar: {e} {e.body[:150]}")
    for iv in ("15m", "1h", "1d"):
        try:
            df = candles("EURUSD", iv)
            if df.empty:
                L.append(f"⚠️ EURUSD {iv}: bo'sh javob")
            else:
                age = (pd.Timestamp.now(tz="UTC") - df.index[-1]).total_seconds() / 60
                L.append(f"✅ EURUSD {iv}: {len(df)} sham, oxirgisi {df.index[-1]:%d.%m %H:%M} UTC ({age:.0f} daq. oldin), close {df['close'].iloc[-1]:.5f}")
        except ExnessError as e:
            L.append(f"❌ EURUSD {iv}: {e} {e.body[:250]}")
    return "\n".join(L)
