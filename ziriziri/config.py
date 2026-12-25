"""Configuration settings for ZiriZiriDTP."""

import os
from pathlib import Path

# Base directories
BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

# Printer Hardware Settings
PRINTER_MAC = os.getenv("PRINTER_MAC", "AA:BB:CC:DE:04:EF")
PRINTER_NAME = os.getenv("PRINTER_NAME", "SWS-PT1")
PRINTER_WIDTH = int(os.getenv("PRINTER_WIDTH", "384"))  # 384 dots (58mm width)
PRINTER_DPI = int(os.getenv("PRINTER_DPI", "203"))
DEFAULT_DENSITY = int(os.getenv("DEFAULT_DENSITY", "1"))  # 0 to 7
DEFAULT_FEED_AFTER = int(os.getenv("DEFAULT_FEED_AFTER", "40"))

# BLE GATT UUIDs
WRITE_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000ffe2-0000-1000-8000-00805f9b34fb"

# System Font Paths
DEFAULT_FONT_PATH = os.getenv(
    "DEFAULT_FONT_PATH",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
)
BOLD_FONT_PATH = os.getenv(
    "BOLD_FONT_PATH",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
)
FALLBACK_FONT_PATH = os.getenv("FALLBACK_FONT_PATH", "")

# Upload / Image Limits
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
MAX_IMAGE_HEIGHT = int(os.getenv("MAX_IMAGE_HEIGHT", "20000"))

# CORS Settings (for local/LAN web apps calling ZiriZiriDTP directly)
DEFAULT_CORS_ORIGIN_REGEX = (
    r"^https?://("
    r"localhost|127\.0\.0\.1|\[::1\]"
    r"|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r")(:\d+)?$"
)
_raw_cors_origins = os.getenv("ZIRIZIRI_CORS_ORIGINS", "")
CORS_ALLOW_ORIGINS = [
    origin.strip() for origin in _raw_cors_origins.split(",") if origin.strip()
]
CORS_ALLOW_ORIGIN_REGEX = (
    None
    if CORS_ALLOW_ORIGINS
    else os.getenv("ZIRIZIRI_CORS_ORIGIN_REGEX", DEFAULT_CORS_ORIGIN_REGEX)
)
