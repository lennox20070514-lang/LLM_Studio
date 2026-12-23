"""Centralized path resolution supporting both source mode and PyInstaller frozen .exe mode.

- BUNDLE_DIR: read-only bundled UI & icon assets (sys._MEIPASS when frozen, repo root in dev)
- APP_DIR:    directory containing the .exe (or repo root in dev)
- DATA_DIR:   portable ./data directory next to the .exe (models, runtimes, SQLite DB, logs, webview cache)
"""

from __future__ import annotations

import sys
from pathlib import Path

FROZEN: bool = bool(getattr(sys, "frozen", False))
APP_DIR: Path = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
BUNDLE_DIR: Path = Path(getattr(sys, "_MEIPASS", APP_DIR))

WEB_DIR: Path = BUNDLE_DIR / "web"
ICON_FILE: Path = BUNDLE_DIR / "assets" / "icon.ico"

DATA_DIR: Path = APP_DIR / "data"
DB_PATH: Path = DATA_DIR / "station.db"
RUNTIMES_DIR: Path = DATA_DIR / "runtimes"
LLAMA_DIR: Path = RUNTIMES_DIR / "llama.cpp"
LLAMA_SERVER_BIN: Path = LLAMA_DIR / "llama-server.exe"
DEFAULT_MODELS_DIR: Path = DATA_DIR / "models"
DEFAULT_GGUF_DIR: Path = DEFAULT_MODELS_DIR / "gguf"
LOGS_DIR: Path = DATA_DIR / "logs"
GATEWAY_LOG: Path = LOGS_DIR / "gateway.log"
LLAMA_LOG: Path = LOGS_DIR / "llama-server.log"
WEBVIEW_PROFILE: Path = DATA_DIR / "webview"
