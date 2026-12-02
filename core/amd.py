"""AMD (Accumulation → Manipulation → Distribution) strategiyasi — forex uchun.

A: yotiq, siqilgan diapazon (likvidlik to'planadi)
M: diapazon chegarasidan tashqariga "stop-hunt" (sweep) va diapazon ichiga qaytish
D: teskari yo'nalishda kuchli displacement sham (diapazon o'rtasidan o'tadi)
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config as C


@dataclass
class Signal:
    pair: str
    tier: str
    side: str                 # "BUY" / "SELL"
    entry: float
    sl: float
    tps: list
    score: int
    grade: str
    time: pd.Timestamp        # displacement shamining vaqti
    rng_hi: float
    rng_lo: float
    i_rng: int                # diapazon boshlanish indeksi (df ichida)
    i_sweep: int
    i_disp: int
    extreme: float            # manipulation ekstremumi
    htf_trend: int
    session: str = ""
    notes: list = field(default_factory=list)
    fvg: tuple = None            # (boshlanish_indeks, quyi, yuqori)
    liq: list = field(default_factory=list)   # ["PDL", "Asian Low", ...] — sweep qilingan likvidlik
    liq_level: float = None
    zone: str = ""               # "Discount" / "Premium"
    zone_pct: float = 0.5
    entry_type: str = "LIMIT"     # "LIMIT" (retrace kutiladi) / "MARKET"
    tp_src: list = field(default_factory=list)   # har TP manbasi: "Range High", "PDH", "R" ...
    market_px: float = 0.0       # displacement yopilish narxi (limit entry bilan solishtirish uchun)

    @property
    def key(self):
        return f"{self.pair}|{self.tier}|{self.side}|{self.time.isoformat()}"


def pip_size(pair: str) -> float:
    return 0.01 if pair.endswith("JPY") else 0.0001


def decimals(pair: str) -> int:
    return 3 if pair.endswith("JPY") else 5


def atr(df: pd.DataFrame, n: int = C.ATR_PERIOD) -> np.ndarray:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(),
                    (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def htf_trend(df: pd.DataFrame) -> int:
    """+1 o'sish, -1 tushish, 0 aniq emas."""
    if df is None or len(df) < 60:
        return 0
    c = df["close"]
    e21 = c.ewm(span=21, adjust=False).mean()
    e55 = c.ewm(span=55, adjust=False).mean()
    if c.iloc[-1] > e55.iloc[-1] and e21.iloc[-1] > e55.iloc[-1] and e55.iloc[-1] > e55.iloc[-6]:
        return 1
    if c.iloc[-1] < e55.iloc[-1] and e21.iloc[-1] < e55.iloc[-1] and e55.iloc[-1] < e55.iloc[-6]:
        return -1
    return 0


def session_of(ts: pd.Timestamp):
    h = ts.hour
    if 7 <= h < 12:
        return "London", 10
    if 12 <= h < 16:
        return "London/New York", 10
    if 16 <= h < 21:
        return "New York", 7
    if 0 <= h < 7:
        return "Asia", 2
    return "Off-hours", 0


def build_targets(ltf, tier, i, side, entry, risk, ar, rh, rl):
    """TP larni tuzilma bo'yicha tanlaydi: diapazon narigi chegarasi, qarama-qarshi likvidlik (PDH/PDL,
    Asian, PWH/PWL). Yetmasa — C.TP_R bilan to'ldiradi. Qaytaradi (tps, manbalar)."""
    buy = side == "BUY"
    cands = []
    far = rh if buy else rl                                   # diapazonning narigi chegarasi
    cands.append((far, "Range High" if buy else "Range Low"))
    opp = "SELL" if buy else "BUY"                            # qarama-qarshi tomon likvidligi
    for name, lvl in liquidity(ltf, tier, i, opp, ar):
        cands.append((lvl, name))
    good = []
    for px, name in cands:
        dist = (px - entry) if buy else (entry - px)
        if dist >= C.MIN_TP1_R * risk:
            good.append((dist, px, name))
    good.sort()
    tps, src, last = [], [], 0.0
    for dist, px, name in good:
        if dist - last < 0.4 * risk:                          # bir-biriga juda yaqin TP larni birlashtiramiz
            continue
        tps.append(px); src.append(name); last = dist
        if len(tps) == 3:
            break
    for r in C.TP_R:                                          # yetishmaganini R bilan to'ldiramiz
        if len(tps) == 3:
            break
        if r * risk > last + 0.4 * risk:
            tps.append(entry + (r * risk if buy else -r * risk)); src.append(f"{r:g}R"); last = r * risk
    while len(tps) < 3:                                       # hali ham yetmasa — oxirgisidan keyin +1R qadam
        last += risk
        tps.append(entry + (last if buy else -last)); src.append(f"{last / risk:.1f}R")
    return tps, src


def session_ok(tier, ts):
    """15m/1h faqat London + NY soatlarida (UTC). 4h — cheklovsiz."""
    return tier == "4h" or C.SESSION_START <= ts.hour < C.SESSION_END


def find_fvg(h, l, side, ar, i, j, last):
    """Displacement oyoqchasidagi Fair Value Gap (3 shamli imbalans). (k-1, quyi, yuqori) yoki None."""
    best = None
    for k in range(max(i, 1), j + 1):
        if k + 1 > last:                       # keyingi sham hali yopilmagan
            continue
        if side == "BUY":
            lo_, hi_ = h[k - 1], l[k + 1]
        else:
            lo_, hi_ = h[k + 1], l[k - 1]
        gap = hi_ - lo_
        if gap >= C.FVG_MIN_ATR * ar and (best is None or gap > best[3]):
            best = (k - 1, float(lo_), float(hi_), gap)
    return best[:3] if best else None


def liquidity(ltf, tier, i, side, ar):
    """Sweep qilingan likvidlik darajalari: Asian range, PDH/PDL (4h uchun o'tgan hafta)."""
    idx = ltf.index
    ts = idx[i]
    day = ts.normalize()
    norm = idx.normalize()
    exp = {"15m": 96, "1h": 24, "4h": 6}[tier]
    buy = side == "BUY"
    lv = []
    # o'tgan kun
    for d in sorted({x for x in norm if x < day}, reverse=True)[:3]:
        seg = ltf[norm == d]
        if len(seg) >= exp * 0.4:
            lv.append(("PDL", float(seg["low"].min())) if buy else ("PDH", float(seg["high"].max())))
            break
    # Osiyo sessiyasi (00:00–07:00 UTC)
    if tier != "4h" and ts.hour >= 7:
        seg = ltf[(norm == day) & (idx.hour < 7)]
        if len(seg) >= exp * 7 / 24 * 0.6:
            lv.append(("Asian Low", float(seg["low"].min())) if buy else ("Asian High", float(seg["high"].max())))
    # o'tgan hafta (faqat 4h)
    if tier == "4h":
        mon = day - pd.Timedelta(days=day.weekday())
        seg = ltf[(idx >= mon - pd.Timedelta(days=7)) & (idx < mon)]
        if len(seg) >= 15:
            lv.append(("PWL", float(seg["low"].min())) if buy else ("PWH", float(seg["high"].max())))
    return lv


def pd_zone(htf, entry, side):
    """HTF dealing range ichida: BUY — Discount, SELL — Premium yaxshi. (nom, foiz) qaytaradi."""
    if htf is None or len(htf) < 20:
        return "", 0.5
    seg = htf.iloc[-60:]
    hi, lo = seg["high"].max(), seg["low"].min()
    if hi <= lo:
        return "", 0.5
    pct = float(min(1.0, max(0.0, (entry - lo) / (hi - lo))))
    return ("Discount" if pct < 0.5 else "Premium"), pct


def _range_ok(h, l, a_ref, lo_i, hi_i):
    """Accumulation diapazonini tekshiradi. Qaytaradi (hi, lo, ratio) yoki None."""
    wh, wl = h[lo_i:hi_i], l[lo_i:hi_i]
    rh, rl = wh.max(), wl.min()
    height = rh - rl
    if height <= 0 or a_ref <= 0:
        return None
    ratio = height / a_ref
    if not (C.RANGE_ATR_MIN <= ratio <= C.RANGE_ATR_MAX):
        return None
    half = len(wh) // 2
    mid1 = (wh[:half].max() + wl[:half].min()) / 2
    mid2 = (wh[half:].max() + wl[half:].min()) / 2
    if abs(mid1 - mid2) > C.FLAT_MAX * height:       # trend bo'lsa — accumulation emas
        return None
    top_t = int(np.sum(wh >= rh - 0.2 * height))
    bot_t = int(np.sum(wl <= rl + 0.2 * height))
    if top_t < 1 or bot_t < 1 or top_t + bot_t < 4:    # chegaralar sinalgan bo'lishi kerak
        return None
    return rh, rl, ratio


def detect(pair: str, tier: str, ltf: pd.DataFrame, htf: pd.DataFrame):
    cfg = C.TIERS[tier]
    n_rng = cfg["range_len"]
    if ltf is None or len(ltf) < n_rng + 30:
        return None
    o, h, l, c = (ltf[k].to_numpy() for k in ("open", "high", "low", "close"))
    a = atr(ltf)
    last = len(ltf) - 1
    trend = htf_trend(htf)

    for j in range(last, last - C.MAX_AGE, -1):                 # displacement
        for i in range(j - 1, max(j - C.MAX_GAP, 1) - 1, -1):   # manipulation
            s = i - n_rng
            if s < 0:
                continue
            rg = _range_ok(h, l, a[i - 1], s, i)
            if not rg:
                continue
            rh, rl, ratio = rg
            ar = a[i - 1]                      # patterndan OLDINGI ATR (barqaror o'lchov)
            mid = (rh + rl) / 2
            body = abs(c[j] - o[j])
            if body < C.DISP_BODY_ATR * ar:
                continue
            side = extreme = None
            if l[i] < rl and c[i] > rl and (rl - l[i]) <= C.SWEEP_DEPTH_MAX * ar \
                    and c[j] > o[j] and c[j] > max(h[i], mid) \
                    and l[i + 1:j + 1].min() >= l[i] \
                    and (j == i + 1 or c[i + 1:j].min() >= rl):
                side, extreme = "BUY", l[i]
            elif h[i] > rh and c[i] < rh and (h[i] - rh) <= C.SWEEP_DEPTH_MAX * ar \
                    and c[j] < o[j] and c[j] < min(l[i], mid) \
                    and (h[i + 1:j + 1].max() <= h[i]) \
                    and (j == i + 1 or c[i + 1:j].max() <= rh):
                side, extreme = "SELL", h[i]
            if not side:
                continue

            # --- HTF trend filtri: teskari yo'nalish rad etiladi ---
            want = 1 if side == "BUY" else -1
            if trend == -want:
                continue

            if not session_ok(tier, ltf.index[j]):                 # past likvidlik soatlari — rad
                continue

            # --- Kirish: LIMIT (retrace kutiladi) yoki MARKET ---
            buy = side == "BUY"
            mkt = float(c[j])
            if C.ENTRY_RETRACE > 0:
                entry = mkt - C.ENTRY_RETRACE * (mkt - l[j]) if buy else mkt + C.ENTRY_RETRACE * (h[j] - mkt)
                etype = "LIMIT"
            else:
                entry, etype = mkt, "MARKET"
            entry = float(entry)
            buf = C.SL_BUFFER_ATR * ar
            sl = float(extreme - buf) if buy else float(extreme + buf)
            risk = abs(entry - sl)
            if not (0.4 * ar <= risk <= 4.5 * ar):
                continue
            spread = C.SPREAD_PIPS.get(pair, C.SPREAD_PIPS_DEFAULT)
            if risk / pip_size(pair) < C.RISK_SPREAD_MULT * spread:   # SL spredga juda yaqin
                continue
            tps, tp_src = build_targets(ltf, tier, i, side, entry, risk, ar, rh, rl)
            if abs(tps[0] - entry) / risk < C.MIN_RR:
                continue

            # --- Yangilik tekshiruvi: displacement dan keyingi shamlar signalni allaqachon eskirtirganmi? ---
            stale = False
            for m in range(j + 1, last + 1):
                if etype == "LIMIT":
                    if (l[m] <= entry) if buy else (h[m] >= entry):      # limit allaqachon to'lgan bo'lardi
                        stale = True
                    if (h[m] >= tps[0]) if buy else (l[m] <= tps[0]):    # harakat allaqachon o'tib ketgan
                        stale = True
                else:
                    stale = stale or abs(c[m] - entry) > 0.3 * ar
                if (l[m] <= sl) if buy else (h[m] >= sl):
                    stale = True
            if stale:
                continue

            # --- Konfluens: FVG, likvidlik, Premium/Discount ---
            fvg = find_fvg(h, l, side, ar, i, j, last)
            swept = []
            for name, lvl in liquidity(ltf, tier, i, side, ar):
                if side == "BUY":
                    ok = l[i] <= lvl + 0.1 * ar and c[i] > lvl and (lvl - l[i]) <= C.SWEEP_DEPTH_MAX * ar
                else:
                    ok = h[i] >= lvl - 0.1 * ar and c[i] < lvl and (h[i] - lvl) <= C.SWEEP_DEPTH_MAX * ar
                if ok:
                    swept.append((name, lvl))
            zone, zpct = pd_zone(htf, entry, side)

            # --- Sifat bali (0-100) ---
            score = 25
            notes = []
            if trend == want:
                score += 15
                notes.append("HTF trend mos")
            else:
                notes.append("HTF neytral")
            rngc = h[i] - l[i]
            wick = ((min(o[i], c[i]) - l[i]) if side == "BUY" else (h[i] - max(o[i], c[i]))) / rngc if rngc else 0
            score += 6 if wick >= 0.5 else 3 if wick >= 0.3 else 0
            depth = ((rl - l[i]) if side == "BUY" else (h[i] - rh)) / ar
            score += 4 if 0.15 <= depth <= 1.0 else 1
            score += int(max(0, min(10, (body / ar - C.DISP_BODY_ATR) * 10)))
            score += int(max(0, min(5, (C.RANGE_ATR_MAX - ratio) / C.RANGE_ATR_MAX * 5)))
            sess, sb = session_of(ltf.index[j])
            score += 3 if tier == "4h" else sb // 2
            if fvg:
                score += 10
                notes.append("FVG")
            if swept:
                score += 12
                notes.append("Liquidity sweep")
            if zone:
                good = (side == "BUY" and zpct < 0.5) or (side == "SELL" and zpct > 0.5)
                bad = (side == "BUY" and zpct > 0.75) or (side == "SELL" and zpct < 0.25)
                score += 8 if good else -10 if bad else 0
            score = int(max(0, min(100, score)))
            if score < C.MIN_SCORE:
                continue
            grade = "A+" if score >= 85 else "A" if score >= 75 else "B"
            return Signal(pair, tier, side, entry, sl, tps, score, grade, ltf.index[j],
                          float(rh), float(rl), s, i, j, float(extreme), trend, sess, notes,
                          fvg, [n for n, _ in swept], (swept[0][1] if swept else None), zone, zpct,
                          etype, tp_src, mkt)
    return None
