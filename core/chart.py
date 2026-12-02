"""Signal kartochkasi: chiroyli qora-ko'k mavzudagi rasm (matplotlib)."""
import io
import threading

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, FancyBboxPatch

import pandas as pd

import config as C
from core.amd import Signal, decimals, pip_size

_RENDER_LOCK = threading.Lock()   # matplotlib pyplot oqim-xavfsiz emas

BG, PANEL, GRID = "#0a0f1e", "#111a30", "#1b2744"
TXT, MUTED = "#e8edf8", "#7d8bad"
UP, DN = "#21d19f", "#ff5d73"
BLUE, GOLD, PURPLE = "#4c8dff", "#ffb547", "#a78bfa"


def _box(ax, x, y, w, h, fc=PANEL, ec=GRID, r=0.02):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                fc=fc, ec=ec, lw=1, transform=ax.transAxes))


def render(sig: Signal, df, last_n: int = 78) -> bytes:
    with _RENDER_LOCK:
        return _render(sig, df, last_n)


def _render(sig: Signal, df, last_n: int = 78) -> bytes:
    dec = decimals(sig.pair)
    f = lambda v: f"{v:.{dec}f}"
    pip = pip_size(sig.pair)
    buy = sig.side == "BUY"
    col = UP if buy else DN

    start = max(0, sig.i_rng - 6, len(df) - last_n)
    d = df.iloc[start:]
    off = start
    n = len(d)
    k = lambda idx: idx - off

    fig = plt.figure(figsize=(9, 11.2), dpi=120, facecolor=BG)

    # ---------- Sarlavha ----------
    hd = fig.add_axes([0, 0.9, 1, 0.1]); hd.axis("off"); hd.set_xlim(0, 1); hd.set_ylim(0, 1)
    hd.text(0.05, 0.56, f"{sig.pair[:3]}/{sig.pair[3:]}", color=TXT, fontsize=30, fontweight="bold", va="center")
    hd.text(0.05, 0.16, f"AMD Strategy  •  {sig.tier}  •  {(sig.time + pd.Timedelta(minutes=C.TF_MINUTES[sig.tier])).strftime('%d %b %Y  %H:%M')} UTC",
            color=MUTED, fontsize=11, va="center")
    _box(hd, 0.70, 0.22, 0.25, 0.56, fc=col, ec=col, r=0.12)
    hd.text(0.825, 0.50, ("▲ BUY" if buy else "▼ SELL"), color="#06101f", fontsize=22,
            fontweight="bold", ha="center", va="center")

    # ---------- Grafik ----------
    ax = fig.add_axes([0.03, 0.305, 0.89, 0.585], facecolor=PANEL)
    right = n + 14
    ax.set_xlim(-1, right)
    lo = min(d["low"].min(), sig.sl); hi = max(d["high"].max(), sig.tps[-1] if buy else d["high"].max())
    lo = min(lo, sig.tps[-1]) if not buy else lo
    if sig.liq_level:
        lo, hi = min(lo, sig.liq_level), max(hi, sig.liq_level)
    pad = (hi - lo) * 0.06
    ax.set_ylim(lo - pad, hi + pad)
    ax.grid(color=GRID, lw=0.6, alpha=0.8)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.yaxis.tick_right()
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.{dec}f}")

    # Accumulation zonasi
    rs, rj = k(sig.i_rng), k(sig.i_disp)
    ax.add_patch(Rectangle((rs - 0.5, sig.rng_lo), (k(sig.i_sweep) - rs) + 1.0, sig.rng_hi - sig.rng_lo,
                           fc=BLUE, alpha=0.13, ec=BLUE, lw=1.2, ls="--"))
    ax.text(rs, sig.rng_hi, "  A · Accumulation", color=BLUE, fontsize=10, fontweight="bold", va="bottom")

    # Likvidlik darajasi (PDL/PDH/Asian/PWL/PWH)
    if sig.liq_level:
        ax.hlines(sig.liq_level, -1, k(sig.i_sweep) + 0.5, color=GOLD, lw=1.2, ls=":", zorder=2)
        ax.text(-0.6, sig.liq_level, f" {sig.liq[0]}  {f(sig.liq_level)}", color=GOLD, fontsize=8.5,
                fontweight="bold", va="bottom" if not buy else "top")
    # Fair Value Gap
    if sig.fvg:
        f0, flo, fhi = sig.fvg
        ax.add_patch(Rectangle((k(f0) - 0.5, flo), (rj - k(f0)) + 3.5, fhi - flo, fc=PURPLE, alpha=0.28,
                               ec=PURPLE, lw=1, zorder=2))
        ax.text(k(f0) - 0.6, (flo + fhi) / 2, "FVG ", color=PURPLE, fontsize=9, fontweight="bold",
                ha="right", va="center", zorder=7)

    # Sham
    for x, (o, h_, l_, c_) in enumerate(zip(d["open"], d["high"], d["low"], d["close"])):
        cc = UP if c_ >= o else DN
        ax.vlines(x, l_, h_, color=cc, lw=1.1, zorder=3)
        ax.add_patch(Rectangle((x - 0.32, min(o, c_)), 0.64, max(abs(c_ - o), (hi - lo) * 0.0008),
                               fc=cc, ec=cc, zorder=4))

    # Manipulation
    xi = k(sig.i_sweep)
    ax.scatter([xi], [sig.extreme], marker="^" if buy else "v", s=130, color=GOLD, zorder=6)
    ax.annotate("M · Manipulation", (xi, sig.extreme),
                xytext=(xi - 2, sig.extreme + (-1 if buy else 1) * (hi - lo) * 0.07),
                color=GOLD, fontsize=10, fontweight="bold", ha="right",
                arrowprops=dict(arrowstyle="-", color=GOLD, lw=1))
    # Distribution
    ax.annotate("D · Distribution", (rj, sig.entry),
                xytext=(rj - 1, sig.entry + (1 if buy else -1) * (hi - lo) * 0.13),
                color=PURPLE, fontsize=10, fontweight="bold", ha="right",
                arrowprops=dict(arrowstyle="->", color=PURPLE, lw=1.6))

    # Entry / SL / TP zonalari
    x0, x1 = rj, right - 0.5
    ax.add_patch(Rectangle((x0, min(sig.entry, sig.sl)), x1 - x0, abs(sig.entry - sig.sl),
                           fc=DN, alpha=0.16, ec="none", zorder=1))
    ax.add_patch(Rectangle((x0, min(sig.entry, sig.tps[-1])), x1 - x0, abs(sig.tps[-1] - sig.entry),
                           fc=UP, alpha=0.10, ec="none", zorder=1))
    ax.hlines(sig.entry, x0, x1, color=TXT, lw=1.3, ls="--", zorder=5)
    ax.hlines(sig.sl, x0, x1, color=DN, lw=1.5, zorder=5)
    ename = "LIMIT" if sig.entry_type == "LIMIT" else "ENTRY"
    labels = [(ename, sig.entry, TXT), ("SL", sig.sl, DN)] + \
             [(f"TP{i + 1}", v, UP) for i, v in enumerate(sig.tps)]
    for name, v, cc in labels:
        if name.startswith("TP"):
            ax.hlines(v, x0, x1, color=UP, lw=1.1, ls=":", zorder=5)
        ax.text(x1 - 0.2, v, f" {name} {f(v)} ", color="#06101f", fontsize=8.5, fontweight="bold",
                ha="right", va="center", zorder=7,
                bbox=dict(boxstyle="round,pad=0.25", fc=cc, ec="none"))

    step = max(1, n // 6)
    ax.set_xticks(range(0, n, step))
    fmt = "%d %b" if sig.tier == "4h" else "%d %b %H:%M"
    ax.set_xticklabels([d.index[x].strftime(fmt) for x in range(0, n, step)], color=MUTED, fontsize=8.5)

    # ---------- Pastki panel ----------
    pn = fig.add_axes([0, 0, 1, 0.295]); pn.axis("off"); pn.set_xlim(0, 1); pn.set_ylim(0, 1)
    risk_p = abs(sig.entry - sig.sl) / pip
    cells = [(("LIMIT ENTRY" if sig.entry_type == "LIMIT" else "ENTRY"), f(sig.entry), TXT, ""), ("STOP LOSS", f(sig.sl), DN, f"-{risk_p:.1f} pips")]
    cells += [(f"TP{i + 1}", f(v), UP, f"+{abs(v - sig.entry) / pip:.1f} pips") for i, v in enumerate(sig.tps)]
    w, gap, x = 0.172, 0.0125, 0.04
    for t, v, cc, sub in cells:
        _box(pn, x, 0.62, w, 0.30)
        pn.text(x + w / 2, 0.86, t, color=MUTED, fontsize=8.5, ha="center", va="center", fontweight="bold")
        pn.text(x + w / 2, 0.76, v, color=cc, fontsize=13, ha="center", va="center", fontweight="bold")
        pn.text(x + w / 2, 0.665, sub, color=MUTED, fontsize=8.5, ha="center", va="center")
        x += w + gap

    # Sifat paneli
    _box(pn, 0.04, 0.27, 0.92, 0.31)
    pn.text(0.06, 0.545, "SIGNAL SIFATI", color=MUTED, fontsize=8.5, fontweight="bold", va="center")
    pn.text(0.94, 0.545, f"{sig.grade}  •  {sig.score}/100", color=GOLD, fontsize=13,
            fontweight="bold", va="center", ha="right")
    pn.add_patch(Rectangle((0.06, 0.465), 0.88, 0.026, fc=GRID, ec="none"))
    pn.add_patch(Rectangle((0.06, 0.465), 0.88 * sig.score / 100, 0.026, fc=GOLD, ec="none"))
    trend = {1: "Yuqori TF: o'sish ↑", -1: "Yuqori TF: tushish ↓", 0: "Yuqori TF: neytral"}[sig.htf_trend]
    rr = lambda t: abs(t - sig.entry) / abs(sig.entry - sig.sl)
    pn.text(0.06, 0.42, f"{trend}   •   Sessiya: {sig.session}   •   R:R 1:{rr(sig.tps[0]):.1f} – 1:{rr(sig.tps[-1]):.1f}",
            color=TXT, fontsize=9.5, va="center")

    good = sig.zone and ((buy and sig.zone_pct < 0.5) or (not buy and sig.zone_pct > 0.5))
    chips = [
        ("FVG ✓" if sig.fvg else "FVG ✗", PURPLE if sig.fvg else "#4b5878"),
        ((f"{sig.liq[0]} sweep ✓" if sig.liq else "Likvidlik ✗"), GOLD if sig.liq else "#4b5878"),
        ((f"{sig.zone} {sig.zone_pct * 100:.0f}% ✓" if good else f"{sig.zone or 'Zona'} {sig.zone_pct * 100:.0f}%"),
         UP if good else "#4b5878"),
    ]
    cx = 0.06
    for text, cc in chips:
        cw = 0.022 + 0.0125 * len(text)
        _box(pn, cx, 0.295, cw, 0.058, fc=BG, ec=cc, r=0.02)
        pn.text(cx + cw / 2, 0.324, text, color=cc, fontsize=9, fontweight="bold", ha="center", va="center")
        cx += cw + 0.02

    pn.text(0.5, 0.15, "A · Accumulation   →   M · Manipulation   →   D · Distribution",
            color=MUTED, fontsize=9.5, ha="center", va="center")
    pn.text(0.5, 0.05, "Moliyaviy maslahat emas. Riskni 1–2% bilan cheklang.",
            color="#4b5878", fontsize=8, ha="center", va="center")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=BG)
    plt.close(fig)
    return buf.getvalue()
