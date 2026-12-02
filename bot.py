"""Forex AMD Signal Bot — Major + Minor juftliklar, rasmli signal kartochkalari."""
import asyncio
import io
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.constants import ParseMode
from telegram.error import Forbidden
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

import config as C
from keepalive import start_self_ping
from core import amd, chart, data, exness, news, risk, store, web

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # token URL'da chiqmasin
log = logging.getLogger("forex-amd")
HTML = ParseMode.HTML


# ======================= Veb-server (health + Mini App) =======================
def start_health():
    web.start(C.PORT)


def chart_kb(cid, sig):
    """Signal ostidagi "Jonli grafik" tugmasi. Shaxsiy chatda — Mini App, guruh/kanalda — oddiy havola."""
    if not C.PUBLIC_URL.startswith("https://"):
        return None
    url = f"{C.PUBLIC_URL}/app?id={store.sid(sig.key)}"
    if isinstance(cid, int) and cid > 0:
        btn = InlineKeyboardButton("📈 Jonli grafik", web_app=WebAppInfo(url=url))
    else:
        btn = InlineKeyboardButton("📈 Jonli grafik", url=url)
    return InlineKeyboardMarkup([[btn]])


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
    log.info("Skan: ishlar=%s, signal=%s, yuklash ok=%s, bo'sh/xato=%s, OANDA ok/xato=%s/%s, Exness ok/xato=%s/%s, zaxira=%s",
             len(jobs), len(res), data.STATS["ok"], data.STATS["empty"],
             data.STATS["oanda_ok"], data.STATS["oanda_err"], data.STATS["exn_ok"], data.STATS["exn_err"],
             data.STATS["fallback"])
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


def close_time(sig: amd.Signal) -> pd.Timestamp:
    """Displacement shami YOPILGAN vaqt (indeksda sham ochilish vaqti turadi)."""
    return sig.time + pd.Timedelta(minutes=C.TF_MINUTES[sig.tier])


def caption(sig: amd.Signal, note: str = "") -> str:
    d, pip = amd.decimals(sig.pair), amd.pip_size(sig.pair)
    f = lambda v: f"{v:.{d}f}"
    emoji = "🟢" if sig.side == "BUY" else "🔴"
    risk_p = abs(sig.entry - sig.sl) / pip
    rr = lambda v: abs(v - sig.entry) / abs(sig.entry - sig.sl)
    src = sig.tp_src or [""] * len(sig.tps)
    tps = "\n".join(f"  ✅ TP{i + 1}: <code>{f(v)}</code>  <i>(+{abs(v - sig.entry) / pip:.1f} pip · "
                    f"{rr(v):.1f}R · {src[i]})</i>" for i, v in enumerate(sig.tps))
    if sig.entry_type == "LIMIT":
        entry = (f"📥 Limit Entry: <code>{f(sig.entry)}</code>\n"
                 f"⏳ <i>Joriy narx {f(sig.market_px)}. Narx entry ga qaytmasa ({C.ENTRY_VALID} sham) — bekor.</i>")
    else:
        entry = f"🎯 Entry (market): <code>{f(sig.entry)}</code>"
    head = f"{note}\n" if note else ""
    return (f"{head}{emoji} <b>{sig.side} · {sig.pair[:3]}/{sig.pair[3:]}</b> · <b>{sig.tier}</b>\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"{entry}\n"
            f"🛑 SL: <code>{f(sig.sl)}</code>  <i>(-{risk_p:.1f} pip)</i>\n"
            f"{tps}\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"⭐ Sifat: <b>{sig.grade}</b> ({sig.score}/100)\n"
            f"🧩 {confluence(sig)}\n"
            f"🛡 TP1 dan keyin SL → break-even\n"
            f"🕒 {close_time(sig):%d.%m %H:%M} UTC")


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


async def cmd_diag(update: Update, ctx):
    """Ma'lumot manbasi diagnostikasi (Exness): ulanish, instrumentlar, so'nggi sham."""
    uid = update.effective_user.id if update.effective_user else 0
    if C.ADMIN_IDS and uid not in C.ADMIN_IDS:
        await update.message.reply_text("Bu buyruq faqat admin uchun.")
        return
    await update.message.reply_text("🔧 Tekshirilmoqda…")
    text = await asyncio.to_thread(exness.diag)
    text = f"Manba: {data.source_name()}\nSaqlash: {store.backend()}\nSizning ID: {uid}\n\n" + text
    await update.message.reply_text(text[:3900], disable_web_page_preview=True)


async def cmd_stats(update: Update, ctx):
    await update.message.reply_text(stats_text(), parse_mode=HTML)


async def cmd_scan(update: Update, ctx):
    await do_scan(update.effective_chat.id, ctx)


def stats_text():
    s = store.stats()
    t = s["total"]
    lines = ["📊 <b>Statistika</b>", "━━━━━━━━━━━━━━",
             f"Jami yopilgan: <b>{t['wins'] + t['loss']}</b>  (ochiq: {s['open']}, kutilmoqda: {s['pending']})",
             f"✅ Yutuq (TP1+): <b>{t['wins']}</b>   ❌ SL: <b>{t['loss']}</b>",
             f"🎯 Aniqlik: <b>{t['rate']:.1f}%</b>",
             f"💰 Natija: <b>{t['r']:+.1f}R</b>  (o'rtacha {t['avg']:+.2f}R / savdo)",
             f"⏭ To'lmagan/o'tkazib yuborilgan: {t['skipped']}   ⏹ Muddati tugagan: {t['exp']}",
             "", "<b>Timeframe bo'yicha:</b>"]
    for k, v in s["tiers"].items():
        lines.append(f"• {k}: {v['wins']}✅ / {v['loss']}❌  →  {v['rate']:.0f}%  ({v['r']:+.1f}R)")
    sp = "/".join(f"{int(x * 100)}" for x in C.TP_SPLIT)
    lines.append(f"\n<i>TP1 dan keyin SL break-even ga o'tadi; R qisman yopish ({sp}%) bo'yicha hisoblanadi. "
                 f"Spred va komissiya hisobga olinmagan. Saqlash: {store.backend()}.</i>")
    return "\n".join(lines)


_scan_lock = asyncio.Lock()
_last_manual = {}
EV_TEXT = {"FILL": "📥 Limit to'ldi", "MISSED": "⌛ Bekor — narx to'lmasdan ketdi",
           "NOFILL": "⌛ Bekor — limit to'lmadi", "SL": "❌ SL", "EXP": "⏹ Muddati tugadi"}


def _ev_text(s, ev):
    name = f"<b>{s['pair'][:3]}/{s['pair'][3:]}</b> · {s['tier']} · {s['side']}"
    if ev in EV_TEXT:
        extra = f" ({s['realized']:+.2f}R)" if ev in ("SL", "EXP") else ""
        return f"{EV_TEXT[ev]} — {name}{extra}"
    if ev.endswith("+BE"):
        return f"🟰 {ev[:3]} olindi, SL break-even da yopildi — {name} ({s['realized']:+.2f}R)"
    if ev == "TP1":
        return f"✅ <b>TP1</b> — {name}\nSL endi break-even (entry) da."
    return f"✅ <b>{ev}</b> — {name}"


async def publish(ctx, found, requester=None):
    """Topilgan signallarni filtrlaydi, yangilarini yozadi va yuboradi.
    Qaytaradi (yangi_soni, avval_yuborilgan_soni, rad_etilgan_sabablar)."""
    chats = store.active_chats()
    new_n = old_n = 0
    rejected = []
    for sig, df in found:
        seen = store.is_seen(sig.key)
        targets, note = [], ""
        if not seen:
            ok, why = risk.check(sig, store.active_signals())
            if not ok:
                rejected.append(f"{sig.pair} {sig.tier}: {why}")
                continue
            blocked, ev = await asyncio.to_thread(news.blocked, sig.pair)
            if blocked:
                rejected.append(f"{sig.pair} {sig.tier}: yangilik ({ev})")
                continue
            if not store.add_signal(sig):
                continue                                    # cooldown yoki dublikat
            new_n += 1
            log.info("SIGNAL %s", sig.key)
            targets = [c for c, v in chats.items() if sig.tier in v["tiers"]]
            if C.CHANNEL_ID:
                targets.append(C.CHANNEL_ID)
            if requester is not None and requester not in targets:
                targets.append(requester)
        elif requester is not None:
            old_n += 1
            targets, note = [requester], "♻️ <i>Avval yuborilgan signal</i>"
        if not targets:
            continue
        png = await asyncio.to_thread(chart.render, sig, df)
        for cid in targets:
            try:
                await ctx.bot.send_photo(cid, io.BytesIO(png), caption=caption(sig, note), parse_mode=HTML,
                                         reply_markup=chart_kb(cid, sig))
            except Forbidden:
                if isinstance(cid, int):
                    store.set_chat(cid, on=False)
            except Exception as e:
                log.warning("send %s: %s", cid, e)
    return new_n, old_n, rejected


async def do_scan(cid, ctx):
    wait = C.MANUAL_SCAN_COOLDOWN - (time.time() - _last_manual.get(cid, 0))
    if wait > 0:
        await ctx.bot.send_message(cid, f"⏳ Iltimos {int(wait) + 1} soniyadan keyin urinib ko'ring.")
        return
    _last_manual[cid] = time.time()
    tiers = store.get_chat(cid)["tiers"] or list(C.TIERS)
    msg = await ctx.bot.send_message(cid, f"🔍 {len(C.PAIRS)} ta juftlik skanerlanmoqda…")
    async with _scan_lock:
        found = await asyncio.to_thread(scan_all, tiers)
        new_n, old_n, rejected = await publish(ctx, found, requester=cid)
    if not found:
        await msg.edit_text("🔎 Hozircha sifatli AMD setup yo'q.\nBot yangi setup chiqsa o'zi yuboradi.")
        return
    txt = f"✅ Yangi: {new_n} · Avval yuborilgan: {old_n}"
    if rejected:
        txt += "\n🚫 Filtr rad etdi:\n" + "\n".join(f"• {r}" for r in rejected[:6])
    await msg.edit_text(txt)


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
        async with _scan_lock:
            found = await asyncio.to_thread(scan_all, list(C.TIERS))
            await publish(ctx, found)
            # natijalarni kuzatish (kirish/TP/SL)
            chats = store.active_chats()
            events = await asyncio.to_thread(store.evaluate, lambda p, t: data.get(p, t))
        for s, ev in events:
            txt = _ev_text(s, ev)
            targets = [c for c, v in chats.items() if s["tier"] in v["tiers"]]
            if C.CHANNEL_ID:
                targets.append(C.CHANNEL_ID)
            for cid in targets:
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
    try:
        store.init()
    except Exception as e:
        raise SystemExit(f"Saqlashni ishga tushirib bo'lmadi: {e}")
    log.info("Ma'lumot manbai: %s", data.source_name())
    start_health()
    start_self_ping()
    app = Application.builder().token(C.BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("scan", cmd_scan))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("diag", cmd_diag))
    app.add_handler(CallbackQueryHandler(on_button))
    app.job_queue.run_repeating(scan_job, interval=C.SCAN_INTERVAL, first=15)
    log.info("Bot ishga tushdi")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
