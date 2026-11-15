"""
Keepalive / Self-ping moduli.

Render bepul tarifi ~15 daqiqa TASHQI HTTP trafik bo'lmasa xizmatni uxlatadi.
Alohida oqimda (thread) o'z ommaviy manziliga (RENDER_EXTERNAL_URL) har ~4 daqiqada
so'rov yuboradi. Alohida oqim — event loop/job_queue muammosi ta'sir qilmaydi.
Qo'shimcha kutubxona kerak emas (urllib). Har ping logga yoziladi.
"""
import logging
import os
import threading
import time
import urllib.request

SELF_PING_URL = os.getenv("SELF_PING_URL") or os.getenv("RENDER_EXTERNAL_URL", "")
SELF_PING_INTERVAL = min(int(os.getenv("SELF_PING_INTERVAL_SECONDS", "240")), 240)

logger = logging.getLogger("forex-amd.keepalive")


def _loop():
    time.sleep(30)
    fails = 0
    while True:
        try:
            req = urllib.request.Request(SELF_PING_URL, headers={"User-Agent": "self-ping"})
            with urllib.request.urlopen(req, timeout=20) as r:
                logger.info("Self-ping OK: %s", r.status)
            fails = 0
        except Exception as e:
            fails += 1
            logger.warning("Self-ping xato (%s): %s", fails, e)
        time.sleep(SELF_PING_INTERVAL if fails == 0 else 60)


def start_self_ping():
    if not SELF_PING_URL:
        logger.warning("RENDER_EXTERNAL_URL topilmadi — self-ping ISHLAMAYDI. "
                       "Web Service ekanini yoki SELF_PING_URL env berilganini tekshiring.")
        return
    threading.Thread(target=_loop, daemon=True, name="self-ping").start()
    logger.info("Self-ping ishga tushdi: %s", SELF_PING_URL)
