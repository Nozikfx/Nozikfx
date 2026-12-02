import os

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID", "")          # ixtiyoriy: kanalga ham yuborish (@kanal yoki -100...)
PORT = int(os.getenv("PORT", "10000"))
PUBLIC_URL = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL", "")).strip().rstrip("/")   # Mini App uchun https manzil
LIVE_TTL = int(os.getenv("LIVE_TTL", "12"))        # jonli grafik shamlarini keshlash (soniya)
DATA_DIR = os.getenv("DATA_DIR", "data")          # DATABASE_URL yo'q bo'lsa — zaxira fayl saqlash
DATABASE_URL = os.getenv("DATABASE_URL", "")      # Neon Postgres ulanish manzili (statistika/obunachilar shu yerda)
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", "180"))   # soniya
# ---- Ma'lumot manbai: Exness API (asosiy) -> OANDA (ixtiyoriy) -> yfinance (zaxira) ----
EXN_API_KEY = os.getenv("EXN_API_KEY", "").strip()                 # exnsk-... (ommaviy kalit identifikatori)
EXN_PRIVATE_KEY = os.getenv("EXN_PRIVATE_KEY", "").strip()         # 128 belgili hex yoki PEM (yashirin!)
EXN_ACCOUNT_ID = os.getenv("EXN_ACCOUNT_ID", "").strip()           # Exness Terminal hisob raqami
EXN_DISCOVERY_BASE_URL = os.getenv("EXN_DISCOVERY_BASE_URL", "https://api.exness.com").strip().rstrip("/")
EXN_ACCESS_POINT = os.getenv("EXN_ACCESS_POINT", "").strip().rstrip("/")   # ixtiyoriy: Access Point ma'lum bo'lsa
EXN_SYMBOL_SUFFIX = os.getenv("EXN_SYMBOL_SUFFIX", "")             # ba'zi hisoblarda EURUSDm kabi qo'shimcha
EXN_PRICE_TYPE = os.getenv("EXN_PRICE_TYPE", "")                   # bo'sh = yuborilmaydi; "both"/"bid"/"ask"
EXN_MIN_INTERVAL = float(os.getenv("EXN_MIN_INTERVAL", "0.25"))    # so'rovlar orasidagi minimal pauza (soniya)
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}  # /diag uchun
# ---- (ixtiyoriy) OANDA v20 ----
OANDA_TOKEN = os.getenv("OANDA_TOKEN", "")                  # Personal Access Token (Manage API Access)
OANDA_ENV = os.getenv("OANDA_ENV", "practice")              # "practice" (demo) yoki "live"
OANDA_FALLBACK = os.getenv("OANDA_FALLBACK", "1") == "1"    # OANDA xato bersa yfinance ga o'tish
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
TF_MINUTES = {"15m": 15, "1h": 60, "4h": 240}

# ---- AMD strategiya parametrlari ----
ATR_PERIOD = 14
RANGE_ATR_MAX = 5.0     # Accumulation diapazoni ATR ga nisbatan maksimal kengligi
RANGE_ATR_MIN = 1.5
FLAT_MAX = 0.40         # diapazon "yotiq" bo'lishi (trend bo'lmasligi)
SWEEP_DEPTH_MAX = 1.6   # Manipulation chuqurligi (ATR) — undan chuqur bo'lsa bu breakout
DISP_BODY_ATR = 0.9     # Distribution (displacement) sham tanasi minimal (ATR)
MAX_GAP = 4             # Manipulation va Distribution orasidagi maksimal shamlar
MAX_AGE = 2             # Signal "yangi" hisoblanishi uchun (oxirgi N sham)
SL_BUFFER_ATR = 0.15
FVG_MIN_ATR = 0.25      # FVG minimal kengligi (ATR). Eski 0.1 deyarli doim "FVG bor" berardi.

# ---- v3: kirish (entry) ----
# 0 = bozor narxi (displacement yopilishi). 0.5 = limit: displacement shamining yopilishi bilan
# past/yuqori orasidagi yarmiga retrace kutiladi (kichikroq SL, yaxshiroq R:R, lekin ba'zan to'lmaydi).
ENTRY_RETRACE = float(os.getenv("ENTRY_RETRACE", "0.5"))
ENTRY_VALID = 4         # limit buyurtma necha sham ichida to'lmasa — bekor (NOFILL)

# ---- v3: TP lar ----
# TP lar tuzilma (diapazon chegarasi, PDH/PDL, Asian, PWH/PWL) bo'yicha; yetmasa — quyidagi R lar bilan to'ldiriladi
TP_R = (1.5, 2.5, 4.0)
MIN_TP1_R = 1.0         # TP1 kamida shuncha R masofada bo'lishi kerak
MIN_RR = 1.2            # TP1 uchun minimal R:R, undan past bo'lsa signal rad etiladi
TP_SPLIT = (0.4, 0.3, 0.3)   # statistika uchun: TP1/TP2/TP3 da pozitsiyani qisman yopish ulushi
EXPIRE_CANDLES = 60     # ochiq signal shuncha shamdan keyin yopiladi (EXP)

# ---- v3: filtrlar ----
SESSION_START, SESSION_END = 7, 20   # UTC; 15m va 1h signallar faqat shu soatlarda (4h — cheklovsiz)
NEWS_FILTER = os.getenv("NEWS_FILTER", "1") == "1"
NEWS_BEFORE_MIN, NEWS_AFTER_MIN = 60, 30   # yuqori ta'sirli yangilikdan oldin/keyin signal bloklanadi
MAX_CCY_EXPOSURE = int(os.getenv("MAX_CCY_EXPOSURE", "2"))   # bitta valyutaga bir yo'nalishda maksimal ochiq signal
COOLDOWN_BARS = 6       # bir xil pair+tier+yo'nalish uchun qayta signal berishdan oldingi kutish (sham)
MANUAL_SCAN_COOLDOWN = 60    # /scan ni bir chatdan qayta chaqirish oralig'i (soniya)
RISK_SPREAD_MULT = 3.0  # SL masofasi spreddan kamida shuncha marta katta bo'lishi kerak
# Taxminiy odatiy spredlar (pip). Brokeringizga qarab o'zgartiring.
SPREAD_PIPS_DEFAULT = 2.0
SPREAD_PIPS = {
    "EURUSD": 0.8, "USDJPY": 1.0, "GBPUSD": 1.2, "USDCHF": 1.5, "AUDUSD": 1.2, "USDCAD": 1.5, "NZDUSD": 1.6,
    "EURGBP": 1.5, "EURJPY": 1.6, "GBPJPY": 2.5, "EURNZD": 4.0, "GBPNZD": 5.0, "GBPAUD": 3.5, "GBPCAD": 3.5,
    "EURAUD": 2.5, "EURCAD": 2.5, "NZDCHF": 3.0, "AUDNZD": 3.0, "NZDCAD": 3.0,
}
