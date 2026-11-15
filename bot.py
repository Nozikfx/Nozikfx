"""Forex AMD Signal Bot — Major + Minor juftliklar, rasmli signal kartochkalari."""
import asyncio
import io
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer

import pandas as pd
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import Forbidden
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

import config as C
from keepalive import start_self_ping
from core import amd, chart, data, store

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # token URL'da chiqmasin
log = logging.getLogger("forex-amd")
HTML = ParseMode.HTML


# ======================= Health server (Render / UptimeRobot) =======================
class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"OK")

    def do_HEAD(self):
        self.send_response(200); self.end_headers()

    def log_message(self, *a):
        pass


def start_health():
    srv = HTTPServer(("0.0.0.0", C.PORT), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log.info("Health server :%s", C.PORT)


# ============================== Skaner ==============================
def _scan_one(job):
    pair, tier = job
    try:
        ltf = data.get(pair, tier)
        if ltf.empty or len(ltf) < 50:
            return None
        delta = data.TF_DELTA[tier]
        if pd.Timestamp.now(tz="UTC") - (ltf.index[-1] + delta) > delta * 1.5:
            return None                                   # bozor yopiq / ma'lumot eskirgan
        htf = data.get(pair, C.TIERS[tier]["htf"])
        sig = amd.detect(pair, tier, ltf, htf)
        return (sig, ltf) if sig else None
    except Exception as e:
        log.warning("scan %s %s: %s", pair, tier, e)
        return None


def scan_all(tiers):
    jobs = [(p, t) for t in tiers for p in C.PAIRS]
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = [r for r in ex.map(_scan_one, jobs) if r]
    log.info("Skan: ishlar=%s, signal=%s, yuklash ok=%s, bo'sh/xato=%s",
             len(jobs), len(res), data.STATS["ok"], data.STATS["empty"])
    return res


# ============================== Xabarlar ==============================
def confluence(sig: amd.Signal) -> str:
    parts = []
    if sig.fvg:
        parts.append("FVG")
    if sig.liq:
        parts.append(f"{sig.liq[0]} sweep")
    if sig.zone:
        parts.append(f"{sig.zone} {sig.zone_pct * 100:.0f}%")
    return "Konfluens: " + (" · ".join(parts) if parts else "yo'q")


def caption(sig: amd.Signal) -> str:
    d, pip = amd.decimals(sig.pair), amd.pip_size(sig.pair)
    f = lambda v: f"{v:.{d}f}"
    emoji = "🟢" if sig.side == "BUY" else "🔴"
    risk = abs(sig.entry - sig.sl) / pip
    tps = "\n".join(f"  ✅ TP{i + 1}: <code>{f(v)}</code>  <i>(+{abs(v - sig.entry) / pip:.1f} pip)</i>"
                    for i, v in enumerate(sig.tps))
    return (f"{emoji} <b>{sig.side} · {sig.pair[:3]}/{sig.pair[3:]}</b> · <b>{sig.tier}</b>\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"🎯 Entry: <code>{f(sig.entry)}</code>\n"
            f"🛑 SL: <code>{f(sig.sl)}</code>  <i>(-{risk:.1f} pip)</i>\n"
            f"{tps}\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"⭐ Sifat: <b>{sig.grade}</b> ({sig.score}/100)\n"
            f"🧩 {confluence(sig)}\n"
            f"🧭 AMD: Accumulation → Manipulation → Distribution")


def main_kb(cid):
    on = store.get_chat(cid)["on"]
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔔 Signallar: YOQILGAN" if on else "🔕 Signallar: O'CHIQ", callback_data="tog")],
        [InlineKeyboardButton("⏱ Timeframelar", callback_data="tf"),
         InlineKeyboardButton("📊 Statistika", callback_data="stats")],
        [InlineKeyboardButton("🔍 Hozir skanerlash", callback_data="scan"),
         InlineKeyboardButton("💱 Juftliklar", callback_data="pairs")],
    ])


def tf_kb(cid):
    sel = store.get_chat(cid)["tiers"]
    rows = [[InlineKeyboardButton(f"{'✅' if t in sel else '⬜'} {t}  ·  {C.TIERS[t]['label']}  (filtr: {C.TIERS[t]['htf']})",
                                  callback_data=f"t:{t}")] for t in C.TIERS]
    rows.append([InlineKeyboardButton("⬅️ Orqaga", callback_data="home")])
    return InlineKeyboardMarkup(rows)


HOME = ("💎 <b>Forex AMD Signal Bot</b>\n\n"
        "Faqat <b>Major</b> va <b>Minor</b> valyuta juftliklari — "
        f"jami <b>{len(C.PAIRS)} ta</b>.\n"
        "Strategiya: <b>AMD</b> (Accumulation → Manipulation → Distribution) "
        "+ yuqori timeframe trend filtri.\n"
        "Har signal — Entry, SL, 3 ta TP bilan <b>rasmli kartochka</b> ko'rinishida keladi.")


# ============================== Handlerlar ==============================
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cid = update.effective_chat.id
    store.set_chat(cid, on=True)
    await update.message.reply_text(HOME, parse_mode=HTML, reply_markup=main_kb(cid))


async def cmd_stats(update: Update, ctx):
    await update.message.reply_text(stats_text(), parse_mode=HTML)


async def cmd_scan(update: Update, ctx):
    await do_scan(update.effective_chat.id, ctx)


def stats_text():
    s = store.stats()
    t = s["total"]
    lines = ["📊 <b>Statistika</b>", "━━━━━━━━━━━━━━",
             f"Jami yopilgan: <b>{t['wins'] + t['loss']}</b>  (ochiq: {s['open']})",
             f"✅ Yutuq (TP1+): <b>{t['wins']}</b>   ❌ SL: <b>{t['loss']}</b>",
             f"🎯 Aniqlik: <b>{t['rate']:.1f}%</b>",
             f"💰 Natija: <b>{t['r']:+.1f}R</b>", "", "<b>Timeframe bo'yicha:</b>"]
    for k, v in s["tiers"].items():
        lines.append(f"• {k}: {v['wins']}✅ / {v['loss']}❌  →  {v['rate']:.0f}%  ({v['r']:+.1f}R)")
    lines.append("\n<i>TP1 ga yetgan signal yutuq hisoblanadi. Natijalar tarixiy emas — bot ishga tushgandan beri.</i>")
    return "\n".join(lines)


async def do_scan(cid, ctx):
    tiers = store.get_chat(cid)["tiers"] or list(C.TIERS)
    msg = await ctx.bot.send_message(cid, f"🔍 {len(C.PAIRS)} ta juftlik skanerlanmoqda…")
    found = await asyncio.to_thread(scan_all, tiers)
    if not found:
        await msg.edit_text("🔎 Hozircha sifatli AMD setup yo'q.\nBot yangi setup chiqsa o'zi yuboradi.")
        return
    await msg.edit_text(f"✅ {len(found)} ta setup topildi:")
    for sig, df in found:
        png = await asyncio.to_thread(chart.render, sig, df)
        await ctx.bot.send_photo(cid, io.BytesIO(png), caption=caption(sig), parse_mode=HTML)


async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    cid = q.message.chat_id
    await q.answer()
    d = q.data
    if d == "tog":
        store.set_chat(cid, on=not store.get_chat(cid)["on"])
        await q.edit_message_reply_markup(main_kb(cid))
    elif d == "tf":
        await q.edit_message_text("⏱ <b>Timeframe tanlang</b>\nHar qatlam o'z yuqori-TF filtri bilan ishlaydi:",
                                  parse_mode=HTML, reply_markup=tf_kb(cid))
    elif d.startswith("t:"):
        t = d[2:]
        sel = store.get_chat(cid)["tiers"]
        sel = [x for x in sel if x != t] if t in sel else sel + [t]
        store.set_chat(cid, tiers=[x for x in C.TIERS if x in sel])
        await q.edit_message_reply_markup(tf_kb(cid))
    elif d == "home":
        await q.edit_message_text(HOME, parse_mode=HTML, reply_markup=main_kb(cid))
    elif d == "stats":
        await q.message.reply_text(stats_text(), parse_mode=HTML)
    elif d == "scan":
        await do_scan(cid, ctx)
    elif d == "pairs":
        txt = ("💱 <b>Major</b>\n" + "  ".join(f"{p[:3]}/{p[3:]}" for p in C.MAJORS) +
               "\n\n💱 <b>Minor (cross)</b>\n" + "  ".join(f"{p[:3]}/{p[3:]}" for p in C.MINORS))
        await q.message.reply_text(txt, parse_mode=HTML)


# ============================== Avto-skaner ==============================
async def scan_job(ctx: ContextTypes.DEFAULT_TYPE):
    try:
        found = await asyncio.to_thread(scan_all, list(C.TIERS))
        chats = store.active_chats()
        for sig, df in found:
            if not store.add_signal(sig):
                continue                                    # allaqachon yuborilgan
            log.info("SIGNAL %s", sig.key)
            png = await asyncio.to_thread(chart.render, sig, df)
            targets = [c for c, v in chats.items() if sig.tier in v["tiers"]]
            if C.CHANNEL_ID:
                targets.append(C.CHANNEL_ID)
            for cid in targets:
                try:
                    await ctx.bot.send_photo(cid, io.BytesIO(png), caption=caption(sig), parse_mode=HTML)
                except Forbidden:
                    if isinstance(cid, int):
                        store.set_chat(cid, on=False)
                except Exception as e:
                    log.warning("send %s: %s", cid, e)
        # natijalarni kuzatish (TP/SL)
        events = await asyncio.to_thread(store.evaluate, lambda p, t: data.get(p, t))
        for s, ev in events:
            icon = "❌" if ev == "SL" else "✅"
            txt = f"{icon} <b>{s['pair'][:3]}/{s['pair'][3:]}</b> · {s['tier']} · {s['side']} → <b>{ev}</b>"
            for cid, v in chats.items():
                if s["tier"] in v["tiers"]:
                    try:
                        await ctx.bot.send_message(cid, txt, parse_mode=HTML)
                    except Exception:
                        pass
    except Exception:
        log.exception("scan_job xatosi")


async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "Bosh menyu"), BotCommand("scan", "Hozir skanerlash"),
        BotCommand("stats", "Statistika")])


def main():
    if not C.BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN o'rnatilmagan")
    start_health()
    start_self_ping()
    app = Application.builder().token(C.BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("scan", cmd_scan))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CallbackQueryHandler(on_button))
    app.job_queue.run_repeating(scan_job, interval=C.SCAN_INTERVAL, first=15)
    log.info("Bot ishga tushdi")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
