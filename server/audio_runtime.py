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

# Verified one-click ready-to-run Audio bundles (TTS + ASR) from k2-fsa/sherpa-onnx Releases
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
        "id": "sense-voice",
        "name": "SenseVoice（中英日韩粤识别）",
        "author": "FunAudioLLM",
        "subkind": "asr",
        "arch": "sense-voice",
        "vramGb": 0.8,
        "sizeGb": 0.98,
        "estMetric": "ASR · 极速精准",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2",
    },
    {
        "id": "whisper-turbo",
        "name": "Whisper Large v3 Turbo（识别）",
        "author": "openai / sherpa",
        "subkind": "asr",
        "arch": "whisper",
        "vramGb": 0.9,
        "sizeGb": 0.53,
        "estMetric": "ASR · 多语种",
        "ready": True,
        "archiveUrl": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-turbo.tar.bz2",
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
            found[b["id"]] = {
                "id": b["id"],
                "category": "audio",
                "subkind": b["subkind"],
                "arch": b["arch"],
                "name": b["name"],
                "vramGb": b["vramGb"],
                "sizeGb": round(total_b / (1024**3), 2),
                "estMetric": b["estMetric"],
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
