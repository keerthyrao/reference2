"""
logger.py - logging setup.

All logging happens in the main process. Worker processes return their
messages (errors, skipped paths) in their results, and the main process logs
them, so only one process ever writes to logs/scan.log.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

LOGGER_NAME = "file_inventory"


def setup_logging(log_dir: Path) -> logging.Logger:
    """Send log lines to logs/scan.log (appended across runs) and to the console."""
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", "%Y-%m-%d %H:%M:%S")

    file_handler = logging.FileHandler(log_dir / "scan.log", encoding="utf-8")
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    logger.addHandler(console)
    return logger


def get_logger() -> logging.Logger:
    return logging.getLogger(LOGGER_NAME)


def fmt_duration(seconds: float) -> str:
    """Format seconds as HH:MM:SS."""
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"
