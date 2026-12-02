# Forex AMD Signal Bot v3.3 (Exness API + jonli grafik)

Faqat Major + Minor juftliklar (28 ta). AMD strategiyasi, rasmli signal kartochkalari.

## Render sozlamalari
- Start Command: `python bot.py`
- Build Command: `pip install -r requirements.txt`
- Environment:
  * `TELEGRAM_BOT_TOKEN` = bot tokeni
  * `PYTHON_VERSION` = `3.11.9`
  * `DATABASE_URL` = **Neon** ulanish manzili (statistika va obunachilar shu yerda saqlanadi)
  * `EXN_API_KEY` = Exness API kalit identifikatori (`exnsk-...`)
  * `EXN_PRIVATE_KEY` = yashirin kalit (128 belgili hex yoki PEM). **Hech kimga bermang**
  * `EXN_ACCOUNT_ID` = Exness Terminal hisob raqami
  * `EXN_DISCOVERY_BASE_URL` = Key Management dagi DNS vidjetidan olingan Gateway manzili (bo'sh bo'lsa `https://api.exness.com`)
  * `EXN_ACCESS_POINT` = (ixtiyoriy) Access Point manzili ma'lum bo'lsa, discovery o'tkazib yuboriladi
  * `EXN_SYMBOL_SUFFIX` = (ixtiyoriy) hisobda nomlar `EURUSDm` kabi bo'lsa `m`
  * `ADMIN_IDS` = (ixtiyoriy) /diag ga ruxsat berilgan Telegram ID lar, vergul bilan
  * `OANDA_TOKEN` = OANDA Personal Access Token (Manage API Access'dan)
  * `OANDA_ENV` = `practice` (demo, standart) yoki `live`. Token qaysi hisobdan olingan bo'lsa shuni qo'ying
  * `OANDA_FALLBACK` = `1` (standart): OANDA xato bersa yfinance ga o'tadi, `0` — o'tmaydi
  * `CHANNEL_ID` = (ixtiyoriy) kanal, masalan `@kanal_nomi` — bot kanalga admin bo'lishi kerak
  * `MIN_SCORE` = (ixtiyoriy) standart 65
  * `ENTRY_RETRACE` = (ixtiyoriy) 0.5 = limit kirish, 0 = bozor narxida (eski usul)
  * `NEWS_FILTER` = (ixtiyoriy) `1` yoqilgan, `0` o'chirilgan
  * `MAX_CCY_EXPOSURE` = (ixtiyoriy) bitta valyutaga limit, standart 2
- UptimeRobot: Render URL ni har 5 daqiqada ping qiling.

## Jonli grafik (Telegram Mini App)
Har signal ostida **📈 Jonli grafik** tugmasi chiqadi: shamli grafik, Entry/SL/TP chiziqlari, har 10 soniyada yangilanadi,
holat (kutilmoqda / ochiq / TP olindi / yopildi) ko'rinib turadi.
- Shaxsiy chatda Mini App sifatida ochiladi, guruh/kanalda oddiy havola sifatida (Telegram cheklovi).
- Manzil Render'dan avtomatik olinadi (`RENDER_EXTERNAL_URL`). Boshqa joyda `PUBLIC_URL=https://...` qo'ying (faqat https).
- Shamlar Exness'dan (yo'q bo'lsa yfinance), hosil bo'layotgan sham bilan; `LIVE_TTL` (standart 12 s) kesh muddati.
- Grafik kutubxonasi (lightweight-charts) CDN dan yuklanadi.

## Exness API (asosiy manba)
1. Personal Area → API → New API key: **faqat Trading → Read-only**, Allowed IPs bo'sh.
2. Yashirin kalit faqat bir marta ko'rsatiladi — Render Environment ga qo'ying.
3. Deploy dan keyin botda **/diag** yuboring: u kalit, Access Point, instrument nomlari va EURUSD shamlarini tekshiradi
   va xatoning aniq sababini ko'rsatadi. Hammasi ✅ bo'lsa log da "Ma'lumot manbai: Exness API → yfinance (zaxira)" chiqadi.
4. Exness xato bersa bot avtomatik yfinance ga o'tadi (log da "Exness ok/xato" hisobi bor).

## OANDA sozlash (ixtiyoriy)
1. oanda.com da **demo (fxTrade Practice)** hisob oching va kiring.
2. My Account → My Services → **Manage API Access** → Generate. Tokenni nusxalang (qayta ko'rsatilmaydi).
3. Render'da `OANDA_TOKEN` ga qo'ying (`OANDA_ENV=practice`). Kod `api-fxpractice.oanda.com` ga ulanadi.
4. Loglarda "Ma'lumot manbai: OANDA (practice)" chiqishi kerak. `401` chiqsa — token yoki OANDA_ENV noto'g'ri.
Token yo'q bo'lsa bot avvalgidek yfinance bilan ishlaydi.

## Neon sozlash
1. neon.tech da loyiha oching → Connection string ni nusxalang (`postgresql://...?sslmode=require`).
2. Render → Environment → `DATABASE_URL` ga qo'ying.
3. Jadval (`kv`) bot birinchi ishga tushganda o'zi yaratiladi. Bazaga ulanib bo'lmasa bot ishga tushmaydi (ma'lumot ustidan yozib yubormaslik uchun).

## v3 da nima o'zgardi
- Saqlash: Render diskidan Neon Postgres ga (yo'q bo'lsa — vaqtinchalik fayl).
- Statistika: TP1 dan keyin SL → break-even; R qisman yopish (40/30/30) bo'yicha; NOFILL/MISSED alohida.
- Kirish: LIMIT (displacement shamining retrace i), to'lmasa 4 shamdan keyin bekor.
- TP lar: diapazon chegarasi va PDH/PDL/Asian/PWH/PWL bo'yicha; yetmasa 1.5R/2.5R/4R bilan to'ldiriladi.
- Filtrlar: sessiya (15m/1h: 07–20 UTC), yuqori ta'sirli yangilik (−60/+30 daq), valyuta ekspozitsiyasi, spredga nisbatan SL, cooldown.
- `/scan` endi signalni bazaga yozadi (dublikat yo'q) va 60 soniyalik cheklovga ega.
- FVG minimal kengligi 0.1 → 0.25 ATR. Kartochkada vaqt — sham YOPILGAN vaqti.

## Buyruqlar
/start — menyu, /scan — hozir skanerlash, /stats — statistika

## Sozlash: `config.py`
Barcha parametrlar shu yerda (TP_R, TP_SPLIT, SPREAD_PIPS, SESSION_START/END, ...).
