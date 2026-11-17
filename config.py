import os

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID", "")          # ixtiyoriy: kanalga ham yuborish (@kanal yoki -100...)
PORT = int(os.getenv("PORT", "10000"))
DATA_DIR = os.getenv("DATA_DIR", "data")
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", "60"))   # soniya
MIN_SCORE = int(os.getenv("MIN_SCORE", "65"))            # signal sifati chegarasi (0-100)

# ---- Faqat valyuta juftliklari: Major + Minor (cross) ----
MAJORS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD"]
MINORS = [
    "EURGBP", "EURJPY", "EURCHF", "EURAUD", "EURCAD", "EURNZD",
    "GBPJPY", "GBPCHF", "GBPAUD", "GBPCAD", "GBPNZD",
    "AUDJPY", "AUDNZD", "AUDCAD", "AUDCHF",
    "NZDJPY", "NZDCAD", "NZDCHF",
    "CADJPY", "CADCHF", "CHFJPY",
]
PAIRS = MAJORS + MINORS

# ---- 3 ta AMD qatlami: signal TF + yuqori TF trend filtri ----
TIERS = {
    "15m": dict(htf="1h", range_len=24, label="Scalp / Intraday"),
    "1h":  dict(htf="4h", range_len=20, label="Intraday / Swing"),
    "4h":  dict(htf="1d", range_len=18, label="Swing"),
}

# ---- AMD strategiya parametrlari ----
ATR_PERIOD = 14
RANGE_ATR_MAX = 5.0     # Accumulation diapazoni ATR ga nisbatan maksimal kengligi
RANGE_ATR_MIN = 1.5
FLAT_MAX = 0.40         # diapazon "yotiq" bo'lishi (trend bo'lmasligi)
SWEEP_DEPTH_MAX = 1.6   # Manipulation chuqurligi (ATR) — undan chuqur bo'lsa bu breakout
DISP_BODY_ATR = 0.9     # Distribution (displacement) sham tanasi minimal (ATR)
MAX_GAP = 4             # Manipulation va Distribution orasidagi maksimal shamlar
MAX_AGE = 2             # Signal "yangi" hisoblanishi uchun (oxirgi N sham)
TP_R = (1.5, 2.5, 4.0)  # Take-profit lar R (risk) ko'paytmasida
SL_BUFFER_ATR = 0.15

# ---- Jonli grafik (Mini App) ----
WEBAPP_URL = (os.getenv("WEBAPP_URL") or os.getenv("RENDER_EXTERNAL_URL", "")).rstrip("/")   # https://...onrender.com
