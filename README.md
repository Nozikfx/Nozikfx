# Forex AMD Signal Bot

Faqat Major + Minor juftliklar (28 ta). AMD strategiyasi, rasmli signal kartochkalari.

## Render sozlamalari
- Start Command: `python bot.py`
- Build Command: `pip install -r requirements.txt`
- Environment:
  - `TELEGRAM_BOT_TOKEN` = bot tokeni
  - `PYTHON_VERSION` = `3.11.9`
  - `CHANNEL_ID` = (ixtiyoriy) kanal, masalan `@kanal_nomi` — bot kanalga admin bo'lishi kerak
  - `MIN_SCORE` = (ixtiyoriy) signal sifati chegarasi, standart 70
- UptimeRobot: Render URL ni har 5 daqiqada ping qiling.

## Strategiya qismlari
- AMD: Accumulation → Manipulation → Distribution
- FVG (displacement oyoqchasida imbalans)
- Likvidlik sweep: Asian range, PDH/PDL (4h uchun o'tgan hafta)
- Premium/Discount zonasi (yuqori TF dealing range)
- Yuqori TF trend filtri, sessiya (London/NY)

## Qatlamlar
| Signal TF | Trend filtri |
|-----------|--------------|
| 15m | 1h |
| 1h  | 4h |
| 4h  | 1d |

## Buyruqlar
/start — menyu, /scan — hozir skanerlash, /stats — statistika

## Sozlash: `config.py`
RANGE_ATR_MAX, DISP_BODY_ATR, TP_R, MIN_SCORE va boshqalar.

## Tezlik
- Skan har 15m/1h/4h sham yopilgan zahoti (+3s, +20s, +45s) va zaxira sifatida har `SCAN_INTERVAL` (60s) da ishlaydi.
- Kesh yangi sham kelgach darhol yangilanadi (eski 45s kutish olib tashlandi).
- Jonli grafik: `/app`, narx 10s da yangilanadi.
