# =========================================================
# LOGS — one logging setup for every script
# =========================================================
# Prints to the screen and saves to 8- data/logs/<file>_<date>.log,
# each line tagged with where it came from ([API], [Browser], [Analysis]).
# =========================================================
import logging
import os
import sys
from datetime import datetime

import config


def setup_logging(tag, file):
    """e.g. setup_logging("API", "api") → 8- data/logs/api_2026_10_27.log, lines tagged [API]."""

    # Windows consoles default to a code page that can't print Arabic or emoji
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    log_file = os.path.join(config.LOG_DIR, f"{file}_{datetime.now():%Y_%m_%d}.log")

    logging.basicConfig(
        level=logging.INFO,
        format=f"%(asctime)s [{tag}] %(levelname)-8s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(log_file, encoding="utf-8")],
    )
