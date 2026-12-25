"""High-compatibility local model auto-scanner & importer for all 4 modalities (LLM / Image / Video / Audio)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from server.paths import DEFAULT_IMAGE_DIR, DEFAULT_VIDEO_DIR

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "$recycle.bin",
    "system volume information",
    ".idea",
    ".vscode",
}

FORMAT_HINTS: dict[str, dict[str, str]] = {
    "llm": {
        "formats": ".gguf（单文件 / 分片 / LM Studio / Ollama 目录）",
        "tip": "选择模型文件夹自动扫描识别，导入不复制原文件。",
    },
    "image": {
        "formats": ".safetensors / .ckpt / .gguf（SDXL / SD1.5 / FLUX / Z-Image / Qwen-Image / SD 3.5）",
        "tip": "自动配对目录内或工作站已有的 VAE 与编码器，导入不复制原文件。",
    },
    "video": {
        "formats": ".gguf / .safetensors（Wan 2.1 / 2.2 / LTX 视频模型目录）",
        "tip": "自动配对目录内或工作站已有的 UMT5 与 VAE，导入不复制原文件。",
    },
    "audio": {
        "formats": ".onnx + tokens.txt 目录（Kokoro / VITS / Piper / SenseVoice / Whisper / Paraformer）",
        "tip": "选择解压后的 sherpa-onnx 模型目录，自动识别 TTS 或 ASR。",
    },
}

_NON_LLM_GGUF_TOKENS = (
    "mmproj",
    "t5-v1_1",
    "t5xxl",
    "umt5",
    "flux1-",
    "flux-2-",
    "flux2-",
    "z_image",
    "z-image",
    "qwen_image",
    "qwen-image",
    "wan2.",
    "wan2-",
    "wan_2.",
    "ltx-video",
    "sd3.5",
    "sd3_",
    "chroma-",
    "hidream",
)


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", text.strip()).strip("-").lower()
    return s[:64] or "local-model"


def _walk_limited(root: Path, max_depth: int = 4):
    root_depth = len(root.resolve().parts)
    for dirpath, dirnames, filenames in os.walk(root):
        cur = Path(dirpath)
        depth = len(cur.resolve().parts) - root_depth
        dirnames[:] = [
            d for d in dirnames if not d.startswith(".") and d.lower() not in SKIP_DIRS
        ]
        if depth >= max_depth:
            dirnames[:] = []
        yield cur, filenames


def _clean_llm_name(stem: str) -> str:
    name = re.sub(r"-\d{5}-of-\d{5}$", "", stem, flags=re.IGNORECASE)
    name = re.sub(
        r"[-_.](?:UD[-_])?(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|MXFP4(?:_[A-Z0-9]+)?|FP8|BF16|F16)$",
        "",
        name,
        flags=re.IGNORECASE,
    )
    return name or stem


def _extract_quant(stem: str) -> str:
    m = re.search(
        r"((?:UD[-_])?(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|MXFP4|FP8|BF16|F16))",
        stem,
        flags=re.IGNORECASE,
    )
    return m.group(1).upper() if m else "GGUF"


def _est_tps(size_gb: float) -> int:
    if size_gb <= 3.5:
        return 115
    if size_gb <= 6.2:
        return 75
    if size_gb <= 9.5:
        return 45
    return 25


def _scan_llm(root: Path) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    files_to_check: list[Path] = []
    if root.is_file():
        files_to_check = [root]
    else:
        for cur, filenames in _walk_limited(root, max_depth=4):
            for fn in sorted(filenames):
                p = cur / fn
                low = fn.lower()
                if low.endswith(".gguf"):
                    files_to_check.append(p)
                elif low.startswith("sha256-") and "." not in fn:
                    # Ollama blob auto-detection via GGUF magic header
                    try:
                        if p.stat().st_size > 100 * 1024 * 1024:
                            with open(p, "rb") as f:
                                if f.read(4) == b"GGUF":
                                    files_to_check.append(p)
                    except OSError:
                        pass

    for fp in files_to_check:
        try:
            st = fp.stat()
        except OSError:
            continue
        if st.st_size < 20 * 1024 * 1024:
            continue
        low = fp.name.lower()
        if any(bad in low for bad in _NON_LLM_GGUF_TOKENS):
            continue

        # Multi-part GGUF shards: only register shard 00001 and sum sibling sizes
        total_bytes = st.st_size
        m_part = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", low)
        if m_part:
            if m_part.group(1) != "00001":
                continue
            prefix = fp.name[: m_part.start()]
            total_bytes = sum(
                sib.stat().st_size
                for sib in fp.parent.glob(f"{prefix}-*-of-*.gguf")
                if sib.is_file()
            )

        resolved = str(fp.resolve())
        if resolved in seen_paths:
            continue
        seen_paths.add(resolved)

        size_gb = round(total_bytes / (1024**3), 2)
        is_ollama = low.startswith("sha256-")
        base_stem = re.sub(r"-\d{5}-of-\d{5}$", "", fp.stem, flags=re.IGNORECASE)
        display_name = (
            f"Ollama-{fp.name[7:15]}" if is_ollama else _clean_llm_name(fp.stem)
        )
        quant = "Ollama GGUF" if is_ollama else _extract_quant(fp.stem)
        mid = f"imp-{_slugify(fp.name[:15] if is_ollama else base_stem)}"
        vram_gb = round(size_gb + 0.85, 1)
        default_ctx = 32768 if size_gb > 7.0 else 65536

        candidates.append(
            {
                "id": mid,
                "category": "llm",
                "name": display_name,
                "formatTag": quant,
                "path": resolved,
                "sizeGb": size_gb,
                "vramGb": vram_gb,
                "defaultCtx": default_ctx,
                "estTps": _est_tps(size_gb),
                "ready": True,
                "imported": True,
            }
        )

    # Disambiguate display names when multiple quants of the same model exist in one folder
    name_counts: dict[str, int] = {}
    for c in candidates:
        name_counts[c["name"]] = name_counts.get(c["name"], 0) + 1
    for c in candidates:
        if name_counts.get(c["name"], 0) > 1 and c.get("formatTag"):
            c["name"] = f"{c['name']} ({c['formatTag']})"
    return candidates


def _collect_shared_assets(roots: list[Path]) -> dict[str, list[Path]]:
    assets: dict[str, list[Path]] = {
        "vae": [],
        "t5xxl": [],
        "clip_l": [],
        "clip_g": [],
        "llm": [],
    }
    for r in roots:
        if not r.exists():
            continue
        for cur, filenames in _walk_limited(r, max_depth=3):
            for fn in sorted(filenames):
                p = cur / fn
                low = fn.lower()
                if not low.endswith((".safetensors", ".gguf", ".sft", ".pt")):
                    continue
                if low in ("ae.safetensors", "ae.sft") or "vae" in low:
                    assets["vae"].append(p)
                elif "t5" in low:
                    assets["t5xxl"].append(p)
                elif "clip_l" in low or "clip-l" in low:
                    assets["clip_l"].append(p)
                elif "clip_g" in low or "clip-g" in low:
                    assets["clip_g"].append(p)
                elif any(k in low for k in ("qwen", "llama", "gemma")) and not any(
                    k in low for k in ("qwen_image", "qwen-image")
                ):
                    assets["llm"].append(p)
    return assets


def _is_helper_component(fp: Path) -> bool:
    low = fp.name.lower()
    if low in ("ae.safetensors", "ae.sft") or "vae" in low:
        return True
    if "t5" in low or "clip_l" in low or "clip-l" in low or "clip_g" in low or "clip-g" in low:
        return True
    if "lora" in str(fp.parent).lower() or "controlnet" in str(fp.parent).lower():
        return True
    return False


def _pick_matching_asset(paths: list[Path], keywords: tuple[str, ...]) -> Path | None:
    for kw in keywords:
        hit = next((p for p in paths if kw in p.name.lower()), None)
        if hit:
            return hit
    return paths[0] if paths else None


def _scan_image(root: Path, extra_download_dir: str | None = None) -> list[dict[str, Any]]:
    search_roots = [root if root.is_dir() else root.parent, DEFAULT_IMAGE_DIR]
    if extra_download_dir:
        cand = Path(extra_download_dir) / "image"
        if cand not in search_roots:
            search_roots.append(cand)
    assets = _collect_shared_assets(search_roots)

    weight_files: list[Path] = []
    if root.is_file():
        weight_files = [root]
    else:
        for cur, filenames in _walk_limited(root, max_depth=4):
            for fn in sorted(filenames):
                p = cur / fn
                if p.suffix.lower() in (".safetensors", ".ckpt", ".gguf"):
                    weight_files.append(p)

    # Check if directory has an image diffusion model (so Qwen/LLM text encoders aren't misclassified)
    has_diffusion = any(
        any(k in p.name.lower() for k in ("flux", "z_image", "z-image", "qwen_image", "qwen-image", "sd3", "chroma"))
        for p in weight_files
    )

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for fp in weight_files:
        try:
            sz = fp.stat().st_size
        except OSError:
            continue
        if sz < 500 * 1024 * 1024:
            continue
        low = fp.name.lower()
        if _is_helper_component(fp):
            continue
        if any(k in low for k in ("wan2.", "wan2-", "wan_2.", "ltx-video", "hunyuanvideo", "cogvideo")):
            continue
        if has_diffusion and any(k in low for k in ("qwen3", "qwen2.5", "llama", "gemma")) and "image" not in low:
            continue

        resolved = str(fp.resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        size_gb = round(sz / (1024**3), 2)
        parent_low = str(fp.parent).lower()

        is_flux2 = "flux-2" in low or "flux2" in low or "klein" in low
        is_flux = ("flux" in low) and not is_flux2
        is_zimg = "z_image" in low or "z-image" in low
        is_qwen_img = "qwen_image" in low or "qwen-image" in low
        is_sd3 = "sd3" in low
        is_split = (
            is_flux2
            or is_flux
            or is_zimg
            or is_qwen_img
            or is_sd3
            or fp.suffix.lower() == ".gguf"
            or any(tag in parent_low for tag in ("diffusion", "unet"))
        )

        slots: dict[str, str] = {}
        missing_notes: list[str] = []
        if is_split:
            slots["diffusion_model"] = resolved
            if is_flux2:
                vae = _pick_matching_asset(assets["vae"], ("flux2", "ae"))
                llm = _pick_matching_asset(assets["llm"], ("qwen3-8b", "qwen3-4b", "qwen"))
                if vae:
                    slots["vae"] = str(vae.resolve())
                else:
                    missing_notes.append("缺 VAE")
                if llm:
                    slots["llm"] = str(llm.resolve())
                else:
                    missing_notes.append("缺 Qwen 编码器")
                fmt_tag = "FLUX.2 组合包"
                steps, cfg, method, ref_mode = 4, 1.0, "euler", "ref"
            elif is_zimg:
                vae = _pick_matching_asset(assets["vae"], ("ae", "flux"))
                llm = _pick_matching_asset(assets["llm"], ("qwen3-4b", "qwen"))
                if vae:
                    slots["vae"] = str(vae.resolve())
                else:
                    missing_notes.append("缺 ae.safetensors")
                if llm:
                    slots["llm"] = str(llm.resolve())
                else:
                    missing_notes.append("缺 Qwen3-4B")
                fmt_tag = "Z-Image 组合包"
                steps, cfg, method, ref_mode = 9, 1.0, "euler", "img2img"
            elif is_qwen_img:
                vae = _pick_matching_asset(assets["vae"], ("qwen",))
                llm = _pick_matching_asset(assets["llm"], ("qwen2.5-vl", "qwen"))
                if vae:
                    slots["vae"] = str(vae.resolve())
                else:
                    missing_notes.append("缺 Qwen VAE")
                if llm:
                    slots["llm"] = str(llm.resolve())
                else:
                    missing_notes.append("缺 Qwen2.5-VL")
                fmt_tag = "Qwen-Image 组合包"
                steps, cfg, method, ref_mode = 20, 2.5, "euler", "img2img"
            elif is_sd3:
                clip_l = _pick_matching_asset(assets["clip_l"], ("clip_l", "clip-l"))
                clip_g = _pick_matching_asset(assets["clip_g"], ("clip_g", "clip-g"))
                t5 = _pick_matching_asset(assets["t5xxl"], ("t5",))
                if clip_l:
                    slots["clip_l"] = str(clip_l.resolve())
                if clip_g:
                    slots["clip_g"] = str(clip_g.resolve())
                if t5:
                    slots["t5xxl"] = str(t5.resolve())
                fmt_tag = "SD 3.5 组合包"
                steps, cfg, method, ref_mode = (4 if "turbo" in low else 20), (1.0 if "turbo" in low else 4.5), "euler", "img2img"
            else:
                vae = _pick_matching_asset(assets["vae"], ("ae", "flux"))
                clip_l = _pick_matching_asset(assets["clip_l"], ("clip_l", "clip-l"))
                t5 = _pick_matching_asset(assets["t5xxl"], ("t5-v1_1", "t5"))
                if vae:
                    slots["vae"] = str(vae.resolve())
                else:
                    missing_notes.append("缺 VAE")
                if clip_l:
                    slots["clip_l"] = str(clip_l.resolve())
                if t5:
                    slots["t5xxl"] = str(t5.resolve())
                fmt_tag = "FLUX 组合包" if is_flux else "Diffusion 权重"
                is_fast = any(k in low for k in ("schnell", "turbo", "lightning"))
                steps = 4 if is_fast else 20
                cfg = 1.0
                method = "euler"
                ref_mode = "ref" if "kontext" in low else "img2img"

            total_bytes = sum(Path(p).stat().st_size for p in set(slots.values()) if Path(p).exists())
            total_gb = round(total_bytes / (1024**3), 2)
            default_size = "1024x1024"
            offload = True
            vram_gb = round(min(11.5, max(4.2, size_gb + 2.2)), 1)
        else:
            # Standalone checkpoint (SDXL / Pony / Illustrious / SD 1.5)
            slots["model"] = resolved
            total_gb = size_gb
            is_sdxl = size_gb >= 4.8 or "xl" in low or "pony" in low or "illustrious" in low
            is_turbo = any(k in low for k in ("turbo", "lightning", "lcm", "hyper"))
            fmt_tag = "SDXL Checkpoint" if is_sdxl else "SD 1.5 Checkpoint"
            default_size = "1024x1024" if is_sdxl else "512x512"
            steps = 6 if is_turbo else 22
            cfg = 1.5 if is_turbo else (5.5 if is_sdxl else 7.0)
            method = "euler_a"
            ref_mode = "img2img"
            offload = size_gb > 6.8
            vram_gb = round(min(11.0, max(3.5, size_gb + 0.8)), 1)

        if missing_notes:
            fmt_tag = f"{fmt_tag}（{' / '.join(missing_notes)}）"

        display_name = fp.stem
        out.append(
            {
                "id": f"imp-img-{_slugify(display_name)}",
                "category": "image",
                "name": display_name,
                "formatTag": fmt_tag,
                "vramGb": vram_gb,
                "sizeGb": total_gb,
                "estMetric": "~6s/图",
                "defaultSize": default_size,
                "refMode": ref_mode,
                "steps": steps,
                "cfgScale": cfg,
                "samplingMethod": method,
                "offloadToCpu": offload,
                "slots": slots,
                "primaryPath": resolved,
                "ready": len(missing_notes) == 0,
                "imported": True,
            }
        )
    return out


def _scan_video(root: Path, extra_download_dir: str | None = None) -> list[dict[str, Any]]:
    search_roots = [root if root.is_dir() else root.parent, DEFAULT_VIDEO_DIR]
    if extra_download_dir:
        cand = Path(extra_download_dir) / "video"
        if cand not in search_roots:
            search_roots.append(cand)
    assets = _collect_shared_assets(search_roots)

    weight_files: list[Path] = []
    if root.is_file():
        weight_files = [root]
    else:
        for cur, filenames in _walk_limited(root, max_depth=4):
            for fn in sorted(filenames):
                p = cur / fn
                if p.suffix.lower() in (".gguf", ".safetensors"):
                    weight_files.append(p)

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for fp in weight_files:
        try:
            sz = fp.stat().st_size
        except OSError:
            continue
        if sz < 500 * 1024 * 1024:
            continue
        low = fp.name.lower()
        if _is_helper_component(fp):
            continue
        resolved = str(fp.resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        size_gb = round(sz / (1024**3), 2)

        is_wan22 = "wan2.2" in low or "wan_2.2" in low or "wan2-2" in low
        is_wan21 = "wan2.1" in low or "wan_2.1" in low or "wan2-1" in low
        is_ltx = "ltx" in low
        slots: dict[str, str] = {"diffusion_model": resolved}
        missing: list[str] = []

        t5 = _pick_matching_asset(assets["t5xxl"], ("umt5", "t5"))
        if t5:
            slots["t5xxl"] = str(t5.resolve())
        else:
            missing.append("缺 UMT5/T5")

        vae_kw = ("wan2.2", "wan_2.2") if is_wan22 else ("ltx",) if is_ltx else ("wan_2.1", "wan2.1", "wan")
        vae = _pick_matching_asset(assets["vae"], vae_kw)
        if vae:
            slots["vae"] = str(vae.resolve())
        else:
            missing.append("缺视频 VAE")

        total_bytes = sum(Path(p).stat().st_size for p in set(slots.values()) if Path(p).exists())
        total_gb = round(total_bytes / (1024**3), 2)
        fmt_tag = (
            "Wan 2.2 视频"
            if is_wan22
            else "Wan 2.1 视频"
            if is_wan21
            else "LTX 视频"
            if is_ltx
            else "视频扩散权重"
        )
        if missing:
            fmt_tag = f"{fmt_tag}（{' / '.join(missing)}）"

        display_name = fp.stem
        out.append(
            {
                "id": f"imp-vid-{_slugify(display_name)}",
                "category": "video",
                "name": display_name,
                "formatTag": fmt_tag,
                "vramGb": round(min(11.8, max(5.5, size_gb + 3.2)), 1),
                "sizeGb": total_gb,
                "estMetric": "~45s/段 · 480P",
                "supportsI2V": is_wan22 or ("i2v" in low) or ("ti2v" in low),
                "defaultWidth": 832,
                "defaultHeight": 480,
                "videoFrames": 33,
                "fps": 16,
                "steps": 20,
                "cfgScale": 5.0 if is_wan22 else 6.0,
                "samplingMethod": "euler",
                "flowShift": 5.0 if is_wan22 else 8.0,
                "offloadToCpu": True,
                "vaeTiling": True,
                "slots": slots,
                "primaryPath": resolved,
                "ready": len(missing) == 0,
                "imported": True,
            }
        )
    return out


def _scan_audio(root: Path) -> list[dict[str, Any]]:
    base = root if root.is_dir() else root.parent
    out: list[dict[str, Any]] = []
    seen_dirs: set[str] = set()

    for cur, filenames in _walk_limited(base, max_depth=4):
        low_files = {fn.lower(): fn for fn in filenames}
        onnx_files = [fn for fn in filenames if fn.lower().endswith(".onnx")]
        has_tokens = any(fn.lower().endswith("tokens.txt") for fn in filenames)
        if not onnx_files or not has_tokens:
            continue

        resolved = str(cur.resolve())
        if resolved in seen_dirs:
            continue
        seen_dirs.add(resolved)

        dir_low = f"{cur.name} {' '.join(onnx_files)}".lower()
        has_voices = "voices.bin" in low_files
        has_enc = any("encoder" in f.lower() for f in onnx_files)
        has_dec = any("decoder" in f.lower() for f in onnx_files)

        if has_voices:
            subkind = "tts"
            arch = "kokoro"
            is_v11 = "1_1" in dir_low or "1.1" in dir_low
            v_profile = "kokoro_v1_1" if is_v11 else "vits_multi"
            spk_count = 103 if is_v11 else 53
            fmt_tag = "Kokoro TTS"
        elif has_enc and has_dec:
            subkind = "asr"
            arch = "whisper"
            v_profile, spk_count = "single", 1
            fmt_tag = "Whisper ASR"
        elif "sense-voice" in dir_low or "sensevoice" in dir_low:
            subkind = "asr"
            arch = "sense-voice"
            v_profile, spk_count = "single", 1
            fmt_tag = "SenseVoice ASR"
        elif "paraformer" in dir_low:
            subkind = "asr"
            arch = "paraformer"
            v_profile, spk_count = "single", 1
            fmt_tag = "Paraformer ASR"
        else:
            subkind = "tts"
            arch = "vits"
            if "fanchen" in dir_low:
                v_profile, spk_count = "vits_multi", 187
            elif "aishell3" in dir_low:
                v_profile, spk_count = "vits_multi", 174
            elif "zh-ll" in dir_low:
                v_profile, spk_count = "vits_multi", 5
            else:
                v_profile, spk_count = "single", 1
            fmt_tag = "VITS / Piper TTS"

        total_b = sum(f.stat().st_size for f in cur.rglob("*") if f.is_file())
        size_gb = round(total_b / (1024**3), 2)
        display_name = cur.name
        out.append(
            {
                "id": f"imp-aud-{_slugify(display_name)}",
                "category": "audio",
                "subkind": subkind,
                "arch": arch,
                "name": display_name,
                "formatTag": fmt_tag,
                "vramGb": round(max(0.2, min(1.5, size_gb + 0.15)), 1),
                "sizeGb": size_gb,
                "estMetric": f"{subkind.upper()} · 本地",
                "voiceProfile": v_profile,
                "speakerCount": spk_count,
                "dir": resolved,
                "modelRoot": resolved,
                "ready": True,
                "imported": True,
            }
        )
    return out


def scan_local_models(
    folder_path: str,
    category: str = "llm",
    extra_download_dir: str | None = None,
) -> dict[str, Any]:
    raw = (folder_path or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("请选择或输入本地模型路径")
    root = Path(raw)
    if not root.exists():
        raise ValueError(f"路径不存在: {raw}")

    cat = category if category in FORMAT_HINTS else "llm"
    if cat == "llm":
        items = _scan_llm(root)
    elif cat == "image":
        items = _scan_image(root, extra_download_dir)
    elif cat == "video":
        items = _scan_video(root, extra_download_dir)
    else:
        items = _scan_audio(root)

    return {
        "path": str(root.resolve()),
        "category": cat,
        "hints": FORMAT_HINTS[cat],
        "items": items,
    }


def is_imported_model_valid(cfg: dict[str, Any]) -> bool:
    cat = cfg.get("category")
    if cat == "llm":
        p = cfg.get("path")
        return bool(p and Path(p).is_file())
    if cat in ("image", "video"):
        slots = cfg.get("slots") or {}
        if not slots:
            return False
        return all(Path(p).is_file() for p in slots.values())
    if cat == "audio":
        mr = cfg.get("modelRoot")
        return bool(mr and Path(mr).is_dir() and any(Path(mr).glob("*.onnx")))
    return False
