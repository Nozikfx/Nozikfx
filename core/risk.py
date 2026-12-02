"""Portfel darajasidagi filtrlar: valyuta bo'yicha umumiy ekspozitsiya."""
import config as C


def exposure(signals) -> dict:
    """Ochiq/kutilayotgan signallardan valyuta ekspozitsiyasi: BUY EURUSD => +EUR, -USD."""
    exp = {}
    for s in signals:
        sgn = 1 if s["side"] == "BUY" else -1
        exp[s["pair"][:3]] = exp.get(s["pair"][:3], 0) + sgn
        exp[s["pair"][3:]] = exp.get(s["pair"][3:], 0) - sgn
    return exp


def check(sig, active) -> tuple:
    """(ok, sabab). Yangi signal qo'shilgach birorta valyuta |ekspozitsiya| > MAX_CCY_EXPOSURE bo'lsa — rad."""
    exp = exposure(active)
    sgn = 1 if sig.side == "BUY" else -1
    for ccy, delta in ((sig.pair[:3], sgn), (sig.pair[3:], -sgn)):
        if abs(exp.get(ccy, 0) + delta) > C.MAX_CCY_EXPOSURE and abs(exp.get(ccy, 0) + delta) > abs(exp.get(ccy, 0)):
            return False, f"{ccy} ekspozitsiyasi limitda ({exp.get(ccy, 0):+d})"
    return True, ""
