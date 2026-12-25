"""Centralized path resolution supporting both source mode and PyInstaller frozen .exe mode.

- BUNDLE_DIR: read-only bundled UI & icon assets (sys._MEIPASS when frozen, repo root in dev)
- APP_DIR:    directory containing the .exe (or repo root in dev)
- DATA_DIR:   portable ./data directory next to the .exe (models, runtimes, SQLite DB, logs, webview cache)
"""

from __future__ import annotations

import os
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
SD_DIR: Path = RUNTIMES_DIR / "sd.cpp"
SD_SERVER_BIN: Path = SD_DIR / "sd-server.exe"
AUDIO_RUNTIME_DIR: Path = RUNTIMES_DIR / "sherpa-onnx"
SHERPA_TTS_BIN: Path = AUDIO_RUNTIME_DIR / "sherpa-onnx-offline-tts.exe"
SHERPA_ASR_BIN: Path = AUDIO_RUNTIME_DIR / "sherpa-onnx-offline.exe"
DEFAULT_MODELS_DIR: Path = DATA_DIR / "models"
DEFAULT_GGUF_DIR: Path = DEFAULT_MODELS_DIR / "gguf"
DEFAULT_IMAGE_DIR: Path = DEFAULT_MODELS_DIR / "image"
DEFAULT_VIDEO_DIR: Path = DEFAULT_MODELS_DIR / "video"
DEFAULT_AUDIO_DIR: Path = DEFAULT_MODELS_DIR / "audio"
OUTPUTS_DIR: Path = DATA_DIR / "outputs"
IMAGES_OUT_DIR: Path = OUTPUTS_DIR / "images"
VIDEOS_OUT_DIR: Path = OUTPUTS_DIR / "videos"
AUDIO_OUT_DIR: Path = OUTPUTS_DIR / "audio"
LOGS_DIR: Path = DATA_DIR / "logs"
GATEWAY_LOG: Path = LOGS_DIR / "gateway.log"
LLAMA_LOG: Path = LOGS_DIR / "llama-server.log"
SD_LOG: Path = LOGS_DIR / "sd-server.log"


def _resolve_webview_profile() -> Path:
    """Keep volatile Chromium WebView2 cache in %LOCALAPPDATA% (outside OneDrive/Desktop sync & read-only dirs)."""
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        cand = Path(local_app) / "LLMStudio" / "webview"
        try:
            cand.mkdir(parents=True, exist_ok=True)
            return cand
        except OSError:
            pass
    return DATA_DIR / "webview"


WEBVIEW_PROFILE: Path = _resolve_webview_profile()
