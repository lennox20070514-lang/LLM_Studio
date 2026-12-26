"""Lightweight sherpa-onnx Audio Runtime (TTS synthesis + ASR transcription, zero PyTorch)."""

from __future__ import annotations

import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from server.paths import AUDIO_OUT_DIR, DEFAULT_AUDIO_DIR, SHERPA_ASR_BIN, SHERPA_TTS_BIN

# Verified one-click self-contained Audio bundles (15 packs: 9 TTS + 6 ASR) from k2-fsa/sherpa-onnx Releases
AUDIO_BUNDLES: list[dict[str, Any]] = [
    {
        "id": "kokoro-multi-lang-v1_1",
        "name": "Kokoro 82M v1.1（中英合成）",
        "author": "hexgrad / sherpa",
        "subkind": "tts",
        "arch": "kokoro",
        "vramGb": 0.4,
        "sizeGb": 0.34,
        "estMetric": "TTS · 103 音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_1.tar.bz2",
    },
    {
        "id": "kokoro-int8-multi-lang-v1_1",
        "name": "Kokoro 82M Int8（轻量中英）",
        "author": "hexgrad / sherpa",
        "subkind": "tts",
        "arch": "kokoro",
        "vramGb": 0.2,
        "sizeGb": 0.14,
        "estMetric": "TTS · 103 音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-int8-multi-lang-v1_1.tar.bz2",
    },
    {
        "id": "vits-melo-tts-zh_en",
        "name": "MeloTTS（中英自然合成）",
        "author": "MyShell / sherpa",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.3,
        "sizeGb": 0.16,
        "estMetric": "TTS · 极速",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2",
    },
    {
        "id": "vits-zh-hf-fanchen-C",
        "name": "VITS 中文多音色（187 声线）",
        "author": "sherpa-onnx",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 187 音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-zh-hf-fanchen-C.tar.bz2",
    },
    {
        "id": "vits-zh-aishell3",
        "name": "VITS AISHELL3 中文（174 声线）",
        "author": "sherpa-onnx",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.14,
        "estMetric": "TTS · 174 音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-zh-aishell3.tar.bz2",
    },
    {
        "id": "sherpa-onnx-vits-zh-ll",
        "name": "VITS 中文自然人声（5 声线）",
        "author": "sherpa-onnx",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 113 MB",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/sherpa-onnx-vits-zh-ll.tar.bz2",
    },
    {
        "id": "vits-piper-zh-huayan",
        "name": "Piper 中文女声 Huayan（超轻）",
        "author": "rhasspy / sherpa",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.1,
        "sizeGb": 0.06,
        "estMetric": "TTS · 64 MB",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-zh_CN-huayan-medium.tar.bz2",
    },
    {
        "id": "vits-piper-en-lessac",
        "name": "Piper 美式英语女声 Lessac",
        "author": "rhasspy / sherpa",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 高清英语",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_US-lessac-high.tar.bz2",
    },
    {
        "id": "vits-piper-en-ryan",
        "name": "Piper 美式英语男声 Ryan",
        "author": "rhasspy / sherpa",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 高清英语",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_US-ryan-high.tar.bz2",
    },
    {
        "id": "sense-voice-int8",
        "name": "SenseVoice Int8（中英日韩粤轻快）",
        "author": "FunAudioLLM",
        "subkind": "asr",
        "arch": "sense-voice",
        "vramGb": 0.3,
        "sizeGb": 0.16,
        "estMetric": "ASR · 158 MB",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09.tar.bz2",
    },
    {
        "id": "sense-voice",
        "name": "SenseVoice 全量（中英日韩粤）",
        "author": "FunAudioLLM",
        "subkind": "asr",
        "arch": "sense-voice",
        "vramGb": 0.8,
        "sizeGb": 0.98,
        "estMetric": "ASR · 精准旗舰",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2",
    },
    {
        "id": "whisper-turbo",
        "name": "Whisper Large v3 Turbo",
        "author": "openai / sherpa",
        "subkind": "asr",
        "arch": "whisper",
        "vramGb": 0.9,
        "sizeGb": 0.53,
        "estMetric": "ASR · 多语种",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-turbo.tar.bz2",
    },
    {
        "id": "whisper-small",
        "name": "Whisper Small（多语轻量）",
        "author": "openai / sherpa",
        "subkind": "asr",
        "arch": "whisper",
        "vramGb": 0.6,
        "sizeGb": 0.60,
        "estMetric": "ASR · 轻量多语",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-small.tar.bz2",
    },
    {
        "id": "paraformer-zh-small",
        "name": "Paraformer 中文极速识别",
        "author": "FunASR / sherpa",
        "subkind": "asr",
        "arch": "paraformer",
        "vramGb": 0.2,
        "sizeGb": 0.07,
        "estMetric": "ASR · 74 MB",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-small-2024-03-09.tar.bz2",
    },
    {
        "id": "paraformer-trilingual",
        "name": "Paraformer 中粤英三语识别",
        "author": "FunASR / sherpa",
        "subkind": "asr",
        "arch": "paraformer",
        "vramGb": 0.9,
        "sizeGb": 0.99,
        "estMetric": "ASR · 普粤英",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-trilingual-zh-cantonese-en.tar.bz2",
    },
    {
        "id": "vits-zh-hf-fanchen-wnj",
        "name": "VITS 中文多音色 WNJ（187 声线）",
        "author": "sherpa-onnx",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 187 音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-zh-hf-fanchen-wnj.tar.bz2",
    },
    {
        "id": "vits-zh-hf-fanchen-unity",
        "name": "VITS 中文多音色 Unity（187 声线）",
        "author": "sherpa-onnx",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 187 音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-zh-hf-fanchen-unity.tar.bz2",
    },
    {
        "id": "vits-icefall-zh-aishell3",
        "name": "VITS 中文极轻多音色（30 MB）",
        "author": "k2-fsa / sherpa",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.1,
        "sizeGb": 0.03,
        "estMetric": "TTS · 174 音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-icefall-zh-aishell3.tar.bz2",
    },
    {
        "id": "vits-zh-hf-keqing",
        "name": "VITS 中文二次元角色音（刻晴风）",
        "author": "sherpa-onnx",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 角色音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-zh-hf-keqing.tar.bz2",
    },
    {
        "id": "vits-zh-hf-bronya",
        "name": "VITS 中文二次元角色音（布洛妮娅风）",
        "author": "sherpa-onnx",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "TTS · 角色音色",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-zh-hf-bronya.tar.bz2",
    },
    {
        "id": "vits-piper-en-gb-jenny",
        "name": "Piper 英式英语女声 Jenny",
        "author": "rhasspy / sherpa",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.1,
        "sizeGb": 0.06,
        "estMetric": "TTS · 英式女声",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_GB-jenny_dioco-medium.tar.bz2",
    },
    {
        "id": "vits-piper-en-gb-alan",
        "name": "Piper 英式英语男声 Alan",
        "author": "rhasspy / sherpa",
        "subkind": "tts",
        "arch": "vits",
        "vramGb": 0.1,
        "sizeGb": 0.06,
        "estMetric": "TTS · 英式男声",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_GB-alan-medium.tar.bz2",
    },
    {
        "id": "whisper-large-v3",
        "name": "Whisper Large v3（多语旗舰）",
        "author": "openai / sherpa",
        "subkind": "asr",
        "arch": "whisper",
        "vramGb": 1.2,
        "sizeGb": 1.00,
        "estMetric": "ASR · 旗舰多语",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-large-v3.tar.bz2",
    },
    {
        "id": "whisper-medium",
        "name": "Whisper Medium（多语精准）",
        "author": "openai / sherpa",
        "subkind": "asr",
        "arch": "whisper",
        "vramGb": 1.6,
        "sizeGb": 1.80,
        "estMetric": "ASR · 精准多语",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-medium.tar.bz2",
    },
    {
        "id": "whisper-tiny",
        "name": "Whisper Tiny（极速轻量 111 MB）",
        "author": "openai / sherpa",
        "subkind": "asr",
        "arch": "whisper",
        "vramGb": 0.2,
        "sizeGb": 0.11,
        "estMetric": "ASR · 111 MB",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-tiny.tar.bz2",
    },
    {
        "id": "paraformer-zh-2024",
        "name": "Paraformer 中文高精度识别",
        "author": "FunASR / sherpa",
        "subkind": "asr",
        "arch": "paraformer",
        "vramGb": 0.9,
        "sizeGb": 0.93,
        "estMetric": "ASR · 高精中文",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-2024-03-09.tar.bz2",
    },
]

AUDIO_BUNDLES_BY_ID: dict[str, dict[str, Any]] = {b["id"]: b for b in AUDIO_BUNDLES}


def _audio_roots(extra_download_dir: str | None = None) -> list[Path]:
    roots: list[Path] = [DEFAULT_AUDIO_DIR]
    if extra_download_dir:
        cand = Path(extra_download_dir) / "audio"
        if cand not in roots:
            roots.append(cand)
    return roots


def _find_model_root(base_dir: Path) -> Path:
    """Handle archives that unpack either directly into base_dir or into one nested directory."""
    if any(base_dir.glob("*.onnx")):
        return base_dir
    for sub in base_dir.iterdir():
        if sub.is_dir() and any(sub.glob("*.onnx")):
            return sub
    return base_dir


def _audio_voice_meta(bundle_id: str) -> tuple[str, int]:
    if bundle_id in ("kokoro-multi-lang-v1_1", "kokoro-int8-multi-lang-v1_1"):
        return "kokoro_v1_1", 103
    if bundle_id in (
        "vits-zh-hf-fanchen-C",
        "vits-zh-hf-fanchen-wnj",
        "vits-zh-hf-fanchen-unity",
    ):
        return "vits_multi", 187
    if bundle_id in ("vits-zh-aishell3", "vits-icefall-zh-aishell3"):
        return "vits_multi", 174
    if bundle_id == "sherpa-onnx-vits-zh-ll":
        return "vits_multi", 5
    return "single", 1


def discover_audio_models(extra_download_dir: str | None = None) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for root in _audio_roots(extra_download_dir):
        if not root.exists():
            continue
        for b in AUDIO_BUNDLES:
            if b["id"] in found:
                continue
            mdir = root / b["id"]
            if not mdir.exists() or not mdir.is_dir():
                continue
            inner = _find_model_root(mdir)
            if not any(inner.glob("*.onnx")):
                continue
            total_b = sum(f.stat().st_size for f in inner.rglob("*") if f.is_file())
            v_profile, spk_count = _audio_voice_meta(b["id"])
            found[b["id"]] = {
                "id": b["id"],
                "category": "audio",
                "subkind": b["subkind"],
                "arch": b["arch"],
                "name": b["name"],
                "vramGb": b["vramGb"],
                "sizeGb": round(total_b / (1024**3), 2),
                "estMetric": b["estMetric"],
                "voiceProfile": v_profile,
                "speakerCount": spk_count,
                "dir": str(mdir.resolve()),
                "modelRoot": str(inner.resolve()),
            }
    return list(found.values())


def _first_file(root: Path, patterns: tuple[str, ...]) -> Path | None:
    for pat in patterns:
        hits = sorted(root.glob(pat))
        if hits:
            return hits[0]
    return None


def _all_files_csv(root: Path, pattern: str) -> str:
    hits = sorted(str(p) for p in root.glob(pattern))
    return ",".join(hits)


class AudioRuntime:
    """Stateless-idle, on-demand TTS + ASR runner (zero idle VRAM, instant activation)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.active_tts: dict[str, Any] | None = None
        self.active_asr: dict[str, Any] | None = None

    def get_running_ids(self) -> list[str]:
        ids: list[str] = []
        if self.active_tts:
            ids.append(self.active_tts["id"])
        if self.active_asr:
            ids.append(self.active_asr["id"])
        return ids

    def get_active_names(self) -> list[str]:
        names: list[str] = []
        if self.active_tts:
            names.append(self.active_tts["name"])
        if self.active_asr:
            names.append(self.active_asr["name"])
        return names

    def start(self, model: dict[str, Any]) -> None:
        subkind = model.get("subkind", "tts")
        if subkind == "tts" and not SHERPA_TTS_BIN.exists():
            raise RuntimeError("尚未安装语音内核（sherpa-onnx），请先在「模型 → 语音」页点击一键安装")
        if subkind == "asr" and not SHERPA_ASR_BIN.exists():
            raise RuntimeError("尚未安装语音内核（sherpa-onnx），请先在「模型 → 语音」页点击一键安装")
        with self._lock:
            if subkind == "asr":
                self.active_asr = model
            else:
                self.active_tts = model

    def stop(self, model_id: str | None = None) -> None:
        with self._lock:
            if model_id is None:
                self.active_tts = None
                self.active_asr = None
            else:
                if self.active_tts and self.active_tts["id"] == model_id:
                    self.active_tts = None
                if self.active_asr and self.active_asr["id"] == model_id:
                    self.active_asr = None

    def synthesize(self, text: str, sid: int = 0, speed: float = 1.0) -> dict[str, Any]:
        if not SHERPA_TTS_BIN.exists():
            raise RuntimeError("尚未安装语音内核（sherpa-onnx）")
        with self._lock:
            m = self.active_tts
        if not m:
            raise RuntimeError("尚未启用语音合成（TTS）模型")

        mroot = Path(m["modelRoot"])
        arch = m.get("arch", "vits")
        AUDIO_OUT_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"tts_{m['id']}_{ts}.wav"
        out_wav = AUDIO_OUT_DIR / fname

        cmd = [str(SHERPA_TTS_BIN)]
        tokens = _first_file(mroot, ("tokens.txt",))
        lexicon = _all_files_csv(mroot, "lexicon*.txt")
        rule_fsts = _all_files_csv(mroot, "*.fst")
        length_scale = max(0.5, min(2.0, 1.0 / max(0.5, float(speed))))

        if arch == "kokoro":
            model_onnx = _first_file(mroot, ("model.onnx", "*.onnx"))
            voices = _first_file(mroot, ("voices.bin",))
            if not model_onnx or not voices or not tokens:
                raise RuntimeError("Kokoro 模型文件不完整")
            cmd += [
                f"--kokoro-model={model_onnx}",
                f"--kokoro-voices={voices}",
                f"--kokoro-tokens={tokens}",
                f"--kokoro-length-scale={length_scale:.3f}",
            ]
            if lexicon:
                cmd += [f"--kokoro-lexicon={lexicon}"]
        else:
            model_onnx = _first_file(mroot, ("model.onnx", "*.onnx"))
            if not model_onnx or not tokens:
                raise RuntimeError("VITS 模型文件不完整")
            cmd += [
                f"--vits-model={model_onnx}",
                f"--vits-tokens={tokens}",
                f"--vits-length-scale={length_scale:.3f}",
            ]
            if lexicon:
                cmd += [f"--vits-lexicon={lexicon}"]

        if rule_fsts:
            cmd += [f"--tts-rule-fsts={rule_fsts}"]

        cmd += [
            f"--sid={max(0, int(sid))}",
            f"--output-filename={out_wav}",
            text.strip(),
        ]

        t0 = time.perf_counter()
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            cwd=str(SHERPA_TTS_BIN.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0 or not out_wav.exists():
            err = (res.stderr or res.stdout or "").strip()[-300:]
            raise RuntimeError(f"语音合成失败: {err}")

        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "filename": fname,
            "path": str(out_wav),
            "url": f"/api/outputs/audio/{fname}",
            "elapsedSec": elapsed,
            "model": m["id"],
            "modelName": m["name"],
        }

    def transcribe(self, audio_bytes: bytes, orig_filename: str = "input.wav") -> dict[str, Any]:
        if not SHERPA_ASR_BIN.exists():
            raise RuntimeError("尚未安装语音内核（sherpa-onnx）")
        with self._lock:
            m = self.active_asr
        if not m:
            raise RuntimeError("尚未启用语音识别（ASR）模型")

        mroot = Path(m["modelRoot"])
        arch = m.get("arch", "sense-voice")
        suffix = Path(orig_filename).suffix.lower() or ".wav"

        with tempfile.TemporaryDirectory(prefix="llmstudio_asr_") as tmp_dir:
            in_path = Path(tmp_dir) / f"in{suffix}"
            in_path.write_bytes(audio_bytes)
            wav_path = in_path

            # Convert non-wav formats via ffmpeg if available
            if suffix != ".wav":
                conv_wav = Path(tmp_dir) / "converted.wav"
                try:
                    c = subprocess.run(
                        ["ffmpeg", "-y", "-i", str(in_path), "-ar", "16000", "-ac", "1", str(conv_wav)],
                        capture_output=True,
                        timeout=30,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if c.returncode == 0 and conv_wav.exists():
                        wav_path = conv_wav
                    else:
                        raise RuntimeError("非 WAV 音频转码失败，请上传 16kHz WAV 或安装 ffmpeg")
                except FileNotFoundError as exc:
                    raise RuntimeError("当前仅直接支持 WAV 音频（如需识别 MP3/M4A 请安装 ffmpeg）") from exc

            tokens = _first_file(mroot, ("*tokens.txt", "tokens.txt"))
            cmd = [str(SHERPA_ASR_BIN)]
            if arch == "sense-voice":
                model_onnx = _first_file(mroot, ("model.int8.onnx", "model.onnx", "*.onnx"))
                if not model_onnx or not tokens:
                    raise RuntimeError("SenseVoice 模型文件不完整")
                cmd += [
                    f"--sense-voice-model={model_onnx}",
                    f"--tokens={tokens}",
                    "--sense-voice-use-itn=true",
                ]
            elif arch == "paraformer":
                model_onnx = _first_file(mroot, ("model.int8.onnx", "model.onnx", "*.onnx"))
                if not model_onnx or not tokens:
                    raise RuntimeError("Paraformer 模型文件不完整")
                cmd += [
                    f"--paraformer={model_onnx}",
                    f"--tokens={tokens}",
                ]
            else:
                enc = _first_file(mroot, ("*encoder.int8.onnx", "*encoder.onnx"))
                dec = _first_file(mroot, ("*decoder.int8.onnx", "*decoder.onnx"))
                if not enc or not dec or not tokens:
                    raise RuntimeError("Whisper 模型文件不完整")
                cmd += [
                    f"--whisper-encoder={enc}",
                    f"--whisper-decoder={dec}",
                    f"--tokens={tokens}",
                ]
            cmd.append(str(wav_path))

            t0 = time.perf_counter()
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                cwd=str(SHERPA_ASR_BIN.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            elapsed = round(time.perf_counter() - t0, 2)
            out = (res.stdout + "\n" + res.stderr).strip()
            if res.returncode != 0:
                raise RuntimeError(f"语音识别失败: {out[-300:]}")

            # Extract JSON {"text": "..."} emitted by sherpa-onnx-offline
            text = ""
            m_json = re.findall(r'"text"\s*:\s*"([^"]*)"', out)
            if m_json:
                text = m_json[-1].strip()
            else:
                lines = [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.startswith("----")]
                text = lines[-1] if lines else ""

        return {
            "text": text,
            "elapsedSec": elapsed,
            "model": m["id"],
            "modelName": m["name"],
        }
