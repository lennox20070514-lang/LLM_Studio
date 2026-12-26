"""LLM Station — Unified FastAPI backend (Web UI + Admin API + Multi-Protocol AI Gateway).

Supports OpenAI Chat Completions (/v1/chat/completions), Anthropic Messages (/v1/messages,
/v1/messages/count_tokens for Claude Code / CC Switch), and OpenAI Responses (/v1/responses
for Codex / CC Switch). Automatically normalizes doubled /v1/v1/* paths.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from server.audio_installer import AudioRuntimeInstaller
from server.audio_runtime import AUDIO_BUNDLES_BY_ID, AudioRuntime, discover_audio_models
from server.db import DEFAULT_DOWNLOAD_DIR, StationDB
from server.downloader import (
    MODEL_CATALOG,
    DownloadManager,
    get_mirrors_with_latency,
    list_repo_quants,
    probe_all_mirrors,
    probe_mirrors_async,
    search_models_paginated,
)
from server.hardware import get_gpu_live, get_hardware_snapshot, warm_hardware_cache_async
from server.local_importer import (
    FORMAT_HINTS,
    is_imported_model_valid,
    scan_local_models,
)
from server.paths import (
    AUDIO_OUT_DIR,
    DATA_DIR,
    GATEWAY_LOG,
    IMAGES_OUT_DIR,
    VIDEOS_OUT_DIR,
    WEB_DIR,
)
from server.protocols import (
    _safe_json_obj,
    gemini_model_info,
    gemini_models_list,
    gemini_request_to_openai,
    normalize_provider_path,
    ollama_chat_to_openai,
    ollama_generate_to_openai,
    ollama_ps_payload,
    ollama_show_payload,
    ollama_tags_payload,
    openai_chunk_to_gemini,
    openai_response_to_gemini,
    openai_response_to_ollama,
)
from server.runtime import INTERNAL_BASE, LlamaRuntime, discover_gguf_models
from server.runtime_installer import RuntimeInstaller
from server.sd_installer import SdRuntimeInstaller
from server.sd_runtime import (
    IMAGE_BUNDLES_BY_ID,
    VIDEO_BUNDLES_BY_ID,
    SdRuntime,
    discover_image_models,
    discover_video_models,
)
from server.updater import AppUpdater
from server.version import APP_NAME, APP_VERSION, GITHUB_URL

GATEWAY_PORT = 8787

db = StationDB()
runtime = LlamaRuntime()
sd_runtime = SdRuntime()
audio_runtime = AudioRuntime()
downloads = DownloadManager()
runtime_installer = RuntimeInstaller()
sd_installer = SdRuntimeInstaller()
audio_installer = AudioRuntimeInstaller()
updater = AppUpdater()

_last_evicted_llm_id: str | None = None
_swap_lock = asyncio.Lock()

_window_activator: Callable[[], bool] | None = None
_tray_disposer: Callable[[], None] | None = None


def register_window_activator(cb: Callable[[], bool]) -> None:
    global _window_activator
    _window_activator = cb


def register_tray_disposer(cb: Callable[[], None]) -> None:
    global _tray_disposer
    _tray_disposer = cb


def _log_gateway(method: str, path: str, status: int, ms: float, note: str = "") -> None:
    try:
        GATEWAY_LOG.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {method} {path} -> {status} ({ms:.0f}ms){' ' + note if note else ''}\n"
        with open(GATEWAY_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    warm_hardware_cache_async()
    probe_mirrors_async()
    updater.check_async()
    yield
    runtime.stop()
    sd_runtime.stop()
    audio_runtime.stop()


app = FastAPI(title=APP_NAME, lifespan=lifespan)

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
_ALLOWED_ADMIN_ORIGINS = {
    f"http://127.0.0.1:{GATEWAY_PORT}",
    f"http://localhost:{GATEWAY_PORT}",
}
_GATEWAY_API_EXACT = {
    "/api/version",
    "/api/tags",
    "/api/ps",
    "/api/show",
    "/api/chat",
    "/api/generate",
    "/api/embed",
    "/api/embeddings",
    "/api/hello",
    "/api/event_logging/batch",
}
MAX_AUDIO_UPLOAD_BYTES = 100 * 1024 * 1024


def _is_gateway_path(path: str) -> bool:
    return path.startswith(("/v1/", "/v1beta/")) or path in _GATEWAY_API_EXACT


@app.middleware("http")
async def normalize_and_log(request: Request, call_next):
    # Normalize provider-specific prefixes (Azure, DashScope, Zhipu, Volcengine, Anthropic, doubled /v1/v1)
    path = normalize_provider_path(request.scope.get("path", ""))
    request.scope["path"] = path

    is_gw = _is_gateway_path(path)
    is_admin_api = path.startswith("/api/") and not is_gw and not path.startswith("/api/outputs/")

    # Handle CORS preflight ONLY for AI gateway routes (never expose admin /api/* cross-origin!)
    if request.method == "OPTIONS":
        if is_gw:
            return JSONResponse(
                status_code=204,
                content=None,
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": "*",
                },
            )
        origin = (request.headers.get("origin") or "").rstrip("/")
        if origin in _ALLOWED_ADMIN_ORIGINS:
            return JSONResponse(
                status_code=204,
                content=None,
                headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type",
                },
            )
        return JSONResponse(status_code=403, content={"detail": "禁止跨站访问管理接口"})

    # Enforce strict loopback + same-origin isolation on all Admin /api/* endpoints
    if is_admin_api:
        client_host = request.client.host if request.client else ""
        if client_host not in _LOOPBACK_HOSTS:
            return JSONResponse(status_code=403, content={"detail": "管理后台仅限本机访问"})
        origin = (request.headers.get("origin") or "").rstrip("/")
        if origin and origin not in _ALLOWED_ADMIN_ORIGINS:
            return JSONResponse(status_code=403, content={"detail": "禁止跨站访问管理接口"})

    t0 = time.perf_counter()
    resp = await call_next(request)
    if is_gw:
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "*"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
    final_path = request.scope.get("path", "")
    if final_path.startswith(("/v1/", "/v1beta/", "/api/chat", "/api/generate", "/api/embed")):
        if final_path != "/api/chat/stream":
            _log_gateway(request.method, final_path, resp.status_code, (time.perf_counter() - t0) * 1000.0)
    return resp


def _collect_unified_downloads(
    rt_status: dict[str, Any],
    sd_status: dict[str, Any],
    audio_status: dict[str, Any],
    upd_status: dict[str, Any],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    # llama.cpp runtime install task
    if rt_status.get("status") in ("installing", "done", "cancelled", "error"):
        st_map = {"installing": "downloading"}
        items.append(
            {
                "id": "__runtime__",
                "name": f"llama.cpp ({rt_status.get('backend') or 'auto'})",
                "kind": "runtime",
                "status": st_map.get(rt_status["status"], rt_status["status"]),
                "pct": rt_status.get("pct", 0),
                "speedMb": rt_status.get("speedMb", 0.0),
                "stage": rt_status.get("stage", ""),
                "error": rt_status.get("error"),
            }
        )
    # stable-diffusion.cpp runtime install task
    if sd_status.get("status") in ("installing", "done", "cancelled", "error"):
        st_map = {"installing": "downloading"}
        items.append(
            {
                "id": "__sd_runtime__",
                "name": f"sd.cpp ({sd_status.get('backend') or 'vulkan'})",
                "kind": "runtime",
                "status": st_map.get(sd_status["status"], sd_status["status"]),
                "pct": sd_status.get("pct", 0),
                "speedMb": sd_status.get("speedMb", 0.0),
                "stage": sd_status.get("stage", ""),
                "error": sd_status.get("error"),
            }
        )
    # sherpa-onnx audio runtime install task
    if audio_status.get("status") in ("installing", "done", "cancelled", "error"):
        st_map = {"installing": "downloading"}
        items.append(
            {
                "id": "__audio_runtime__",
                "name": "sherpa-onnx 语音内核",
                "kind": "runtime",
                "status": st_map.get(audio_status["status"], audio_status["status"]),
                "pct": audio_status.get("pct", 0),
                "speedMb": audio_status.get("speedMb", 0.0),
                "stage": audio_status.get("stage", ""),
                "error": audio_status.get("error"),
            }
        )
    # Self-update download task
    if upd_status.get("status") in ("downloading", "applying"):
        items.append(
            {
                "id": "__update__",
                "name": f"{APP_NAME} v{upd_status.get('latestVersion') or ''}",
                "kind": "update",
                "status": "downloading",
                "pct": upd_status.get("pct", 0),
                "speedMb": upd_status.get("speedMb", 0.0),
                "stage": "应用更新并重启…" if upd_status["status"] == "applying" else "下载更新包…",
                "error": upd_status.get("error"),
            }
        )
    # Model & bundle downloads
    for task in downloads.get_active().values():
        items.append(task)
    return items


def _norm_path(p: str | None) -> str:
    if not p:
        return ""
    try:
        return os.path.normcase(str(Path(p).resolve()))
    except Exception:
        return os.path.normcase(str(p))


def _model_path_key(m: dict[str, Any]) -> str:
    for k in ("path", "primaryPath", "modelRoot", "dir"):
        val = m.get(k)
        if val:
            return _norm_path(str(val))
    return ""


def _merge_imported(
    discovered: list[dict[str, Any]], category: str
) -> list[dict[str, Any]]:
    out = list(discovered)
    seen_ids = {m["id"] for m in out}
    seen_paths = {_model_path_key(m) for m in out if _model_path_key(m)}
    for im in db.list_imported_models(category):
        if not is_imported_model_valid(im):
            continue
        pk = _model_path_key(im)
        if im["id"] in seen_ids or (pk and pk in seen_paths):
            continue
        seen_ids.add(im["id"])
        if pk:
            seen_paths.add(pk)
        out.append(im)
    return out


def _all_llm_models(download_dir: str) -> list[dict[str, Any]]:
    return _merge_imported(discover_gguf_models(download_dir), "llm")


def _all_image_models(download_dir: str) -> list[dict[str, Any]]:
    return _merge_imported(discover_image_models(download_dir), "image")


def _all_video_models(download_dir: str) -> list[dict[str, Any]]:
    return _merge_imported(discover_video_models(download_dir), "video")


def _all_audio_models(download_dir: str) -> list[dict[str, Any]]:
    return _merge_imported(discover_audio_models(download_dir), "audio")


def _all_models_by_category(category: str, download_dir: str) -> list[dict[str, Any]]:
    if category == "image":
        return _all_image_models(download_dir)
    if category == "video":
        return _all_video_models(download_dir)
    if category == "audio":
        return _all_audio_models(download_dir)
    return _all_llm_models(download_dir)


def _build_snapshot() -> dict[str, Any]:
    settings = db.get_settings()
    hw = get_hardware_snapshot()
    discovered_llm = _all_llm_models(settings["downloadDir"])
    discovered_img = _all_image_models(settings["downloadDir"])
    discovered_vid = _all_video_models(settings["downloadDir"])
    discovered_aud = _all_audio_models(settings["downloadDir"])
    stats_map = db.get_all_model_stats()
    running_ids = (
        runtime.get_running_ids()
        + sd_runtime.get_running_ids()
        + audio_runtime.get_running_ids()
    )
    rt_status = runtime_installer.get_status(hw["gpu"], hw["driver"])
    sd_status = sd_installer.get_status(hw["gpu"])
    audio_status = audio_installer.get_status()
    upd_status = updater.get_status()

    models = []
    benchmarks: dict[str, Any] = {}
    for m in discovered_llm:
        st = stats_map.get(m["id"], {})
        if st.get("bench"):
            benchmarks[m["id"]] = st["bench"]
        models.append(
            {
                "id": m["id"],
                "category": "llm",
                "name": m["name"],
                "vramGb": m["vramGb"],
                "sizeGb": m["sizeGb"],
                "defaultCtx": m["defaultCtx"],
                "ctxSize": st.get("lastCtxSize") or m["defaultCtx"],
                "estTps": m["estTps"],
                "measuredTps": st.get("measuredTps"),
                "tokens": st.get("tokens", 0),
                "cacheHit": st.get("cacheHit", 0.0),
                "imported": bool(m.get("imported")),
            }
        )
    for im in discovered_img:
        models.append(
            {
                "id": im["id"],
                "category": "image",
                "name": im["name"],
                "vramGb": im["vramGb"],
                "sizeGb": im["sizeGb"],
                "estMetric": im.get("estMetric", "~5s/图"),
                "defaultSize": im.get("defaultSize", "1024x1024"),
                "refMode": im.get("refMode", "img2img"),
                "imported": bool(im.get("imported")),
            }
        )
    for vm in discovered_vid:
        models.append(
            {
                "id": vm["id"],
                "category": "video",
                "name": vm["name"],
                "vramGb": vm["vramGb"],
                "sizeGb": vm["sizeGb"],
                "estMetric": vm.get("estMetric", "~45s/段"),
                "supportsI2V": bool(vm.get("supportsI2V")),
                "defaultWidth": vm.get("defaultWidth", 832),
                "defaultHeight": vm.get("defaultHeight", 480),
                "videoFrames": vm.get("videoFrames", 33),
                "fps": vm.get("fps", 16),
                "imported": bool(vm.get("imported")),
            }
        )
    for am in discovered_aud:
        models.append(
            {
                "id": am["id"],
                "category": "audio",
                "subkind": am.get("subkind", "tts"),
                "name": am["name"],
                "vramGb": am["vramGb"],
                "sizeGb": am["sizeGb"],
                "estMetric": am.get("estMetric", "语音"),
                "voiceProfile": am.get("voiceProfile", "single"),
                "speakerCount": am.get("speakerCount", 1),
                "imported": bool(am.get("imported")),
            }
        )

    lan_ip = hw.get("lanIp") or "127.0.0.1"
    return {
        "app": {
            "name": APP_NAME,
            "version": APP_VERSION,
            "githubUrl": GITHUB_URL,
        },
        "hardware": {
            **hw,
            "sdRuntime": "stable-diffusion.cpp" if sd_status["installed"] else "未安装",
            "audioRuntime": "sherpa-onnx" if audio_status["installed"] else "未安装",
        },
        "vramUsedGb": hw["vramUsedGb"],
        "gateway": {
            "baseUrl": f"http://127.0.0.1:{GATEWAY_PORT}/v1",
            "lanBaseUrl": f"http://{lan_ip}:{GATEWAY_PORT}/v1",
            "modelAlias": "local",
            "allowLan": settings["allowLan"],
        },
        "smartModality": settings["smartModality"],
        "minimizeToTray": settings["minimizeToTray"],
        "activeMirror": settings["activeMirror"],
        "downloadDir": settings["downloadDir"],
        "defaultDownloadDir": DEFAULT_DOWNLOAD_DIR,
        "theme": {
            "mode": settings["themeMode"],
            "palette": settings["themePalette"],
            "customBg": settings["themeCustomBg"],
            "customAccent": settings["themeCustomAccent"],
        },
        "mirrors": get_mirrors_with_latency(),
        "catalog": MODEL_CATALOG,
        "importHints": FORMAT_HINTS,
        "downloads": downloads.get_active(),
        "downloadQueue": _collect_unified_downloads(rt_status, sd_status, audio_status, upd_status),
        "runtime": rt_status,
        "sdRuntime": sd_status,
        "audioRuntime": audio_status,
        "update": upd_status,
        "runningModelIds": running_ids,
        "activeConfig": {
            "ctxSize": runtime.active_ctx_size if runtime.get_running_ids() else settings["ctxSize"],
            "thinking": settings["thinking"],
        },
        "benchmarks": benchmarks,
        "models": models,
        "keys": db.list_keys(),
        "dailySeries": db.get_daily_series(364),
        "sponsor": db.get_sponsor_state(),
    }


# ---------------- Admin API ----------------


@app.get("/api/snapshot")
def api_snapshot():
    return _build_snapshot()


@app.get("/api/telemetry")
def api_telemetry():
    hw = get_hardware_snapshot()
    rt_status = runtime_installer.get_status(hw["gpu"], hw["driver"])
    sd_status = sd_installer.get_status(hw["gpu"])
    audio_status = audio_installer.get_status()
    upd_status = updater.get_status()
    return {
        "app": APP_NAME,
        "vramUsedGb": hw["vramUsedGb"],
        "vramTotalGb": hw["vramTotalGb"],
        "runningModelIds": (
            runtime.get_running_ids()
            + sd_runtime.get_running_ids()
            + audio_runtime.get_running_ids()
        ),
        "downloads": downloads.get_active(),
        "downloadQueue": _collect_unified_downloads(rt_status, sd_status, audio_status, upd_status),
        "runtime": rt_status,
        "sdRuntime": sd_status,
        "audioRuntime": audio_status,
        "update": upd_status,
    }


@app.post("/api/downloads/{task_id}/pause")
def api_pause_download(task_id: str):
    downloads.pause(task_id)
    return {"snapshot": _build_snapshot()}


@app.post("/api/downloads/{task_id}/resume")
def api_resume_download(task_id: str):
    downloads.resume(task_id)
    return {"snapshot": _build_snapshot()}


@app.post("/api/downloads/{task_id}/cancel")
def api_cancel_download(task_id: str):
    if task_id == "__runtime__":
        runtime_installer.cancel()
    elif task_id == "__sd_runtime__":
        sd_installer.cancel()
    elif task_id == "__audio_runtime__":
        audio_installer.cancel()
    elif task_id == "__update__":
        updater.cancel_download()
    else:
        downloads.cancel(task_id)
    return {"snapshot": _build_snapshot()}


@app.post("/api/window/show")
def api_window_show():
    shown = bool(_window_activator and _window_activator())
    return {"shown": shown}


class OpenDirReq(BaseModel):
    target: str = "models"  # models | logs


@app.post("/api/system/open-dir")
def api_open_dir(req: OpenDirReq):
    settings = db.get_settings()
    if req.target == "logs":
        p = DATA_DIR / "logs"
    elif req.target == "models":
        base = Path(settings["downloadDir"])
        gguf = base / "gguf"
        p = gguf if gguf.exists() else base
    else:
        raise HTTPException(status_code=400, detail="仅支持打开模型或日志目录")
    p.mkdir(parents=True, exist_ok=True)
    if not p.is_dir():
        raise HTTPException(status_code=400, detail="目标路径不是有效文件夹")
    try:
        os.startfile(str(p.resolve()))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法打开目录: {exc}") from exc
    return {"opened": str(p.resolve())}


@app.get("/api/logs")
def api_get_logs(lines: int = 80):
    n = max(10, min(300, int(lines)))
    gw_tail = ""
    try:
        if GATEWAY_LOG.exists():
            gw_tail = "\n".join(
                GATEWAY_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
            )
    except Exception:
        pass
    return {
        "llama": runtime.get_log_tail(n),
        "sd": sd_runtime.get_log_tail(n),
        "gateway": gw_tail,
    }


@app.post("/api/downloads/clear")
def api_clear_downloads():
    downloads.clear_finished()
    runtime_installer.clear_finished()
    sd_installer.clear_finished()
    audio_installer.clear_finished()
    return {"snapshot": _build_snapshot()}


class SponsorActionReq(BaseModel):
    action: str  # donated | refuse


@app.post("/api/settings/sponsor")
def api_sponsor_action(req: SponsorActionReq):
    if req.action not in ("donated", "refuse"):
        raise HTTPException(status_code=400, detail="不支持的操作")
    db.record_sponsor_action(req.action)
    return {"snapshot": _build_snapshot()}


@app.post("/api/update/check")
async def api_check_update():
    st = await asyncio.to_thread(updater.check)
    return {"update": st, "snapshot": _build_snapshot()}


@app.post("/api/update/apply")
def api_apply_update():
    settings = db.get_settings()
    prefer_domestic = settings["activeMirror"] in ("modelscope", "hf-mirror")
    try:
        def _stop_for_update() -> None:
            runtime.stop()
            sd_runtime.stop()
            audio_runtime.stop()
            if _tray_disposer is not None:
                try:
                    _tray_disposer()
                except Exception:
                    pass

        st = updater.start_update(
            prefer_domestic=prefer_domestic,
            stop_runtime_cb=_stop_for_update,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"update": st, "snapshot": _build_snapshot()}


@app.delete("/api/models/{model_id}")
async def api_delete_model(model_id: str):
    # Imported external models: unlink ONLY from SQLite registry, NEVER delete user's original files
    imported_match = next(
        (m for m in db.list_imported_models() if m["id"] == model_id), None
    )
    if imported_match:
        cat = imported_match.get("category")
        if cat == "llm" and runtime.is_alive() and runtime.active_model_id == model_id:
            await asyncio.to_thread(runtime.stop)
        elif cat in ("image", "video") and sd_runtime.is_alive() and sd_runtime.active_model_id == model_id:
            await asyncio.to_thread(sd_runtime.stop)
        elif cat == "audio":
            audio_runtime.stop(model_id)
        db.delete_imported_model(model_id)
        return {"removedImport": True, "snapshot": _build_snapshot()}

    settings = db.get_settings()
    discovered_llm = discover_gguf_models(settings["downloadDir"])
    target_llm = next((m for m in discovered_llm if m["id"] == model_id), None)
    if target_llm:
        if runtime.is_alive() and runtime.active_model_id == model_id:
            await asyncio.to_thread(runtime.stop)
        p = Path(target_llm["path"])
        try:
            if p.exists():
                p.unlink()
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"删除模型文件失败: {exc}") from exc
        return {"snapshot": _build_snapshot()}

    discovered_img = discover_image_models(settings["downloadDir"])
    target_img = next((m for m in discovered_img if m["id"] == model_id), None)
    if target_img:
        if sd_runtime.is_alive() and sd_runtime.active_model_id == model_id:
            await asyncio.to_thread(sd_runtime.stop)
        p = Path(target_img["primaryPath"])
        try:
            if p.exists():
                p.unlink()
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"删除图像模型失败: {exc}") from exc
        return {"snapshot": _build_snapshot()}

    discovered_vid = discover_video_models(settings["downloadDir"])
    target_vid = next((m for m in discovered_vid if m["id"] == model_id), None)
    if target_vid:
        if sd_runtime.is_alive() and sd_runtime.active_model_id == model_id:
            await asyncio.to_thread(sd_runtime.stop)
        p = Path(target_vid["primaryPath"])
        try:
            if p.exists():
                p.unlink()
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"删除视频模型失败: {exc}") from exc
        return {"snapshot": _build_snapshot()}

    discovered_aud = discover_audio_models(settings["downloadDir"])
    target_aud = next((m for m in discovered_aud if m["id"] == model_id), None)
    if target_aud:
        audio_runtime.stop(model_id)
        d = Path(target_aud["dir"])
        try:
            if d.exists():
                shutil.rmtree(d)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"删除语音模型失败: {exc}") from exc
        return {"snapshot": _build_snapshot()}

    raise HTTPException(status_code=404, detail="模型不存在")


class InstallRuntimeReq(BaseModel):
    backend: str | None = None


@app.post("/api/runtime/install")
async def api_install_runtime(req: InstallRuntimeReq):
    # Stop any running llama-server first so executables/DLLs can be replaced cleanly on Windows
    if runtime.is_alive():
        await asyncio.to_thread(runtime.stop)
    hw = get_hardware_snapshot()
    settings = db.get_settings()
    st = runtime_installer.get_status(hw["gpu"], hw["driver"])
    backend = req.backend or st["recommended"]
    try:
        task = runtime_installer.start_install(backend, settings["activeMirror"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"runtime": task, "snapshot": _build_snapshot()}


@app.post("/api/sd-runtime/install")
async def api_install_sd_runtime(req: InstallRuntimeReq):
    if sd_runtime.is_alive():
        await asyncio.to_thread(sd_runtime.stop)
    hw = get_hardware_snapshot()
    settings = db.get_settings()
    st = sd_installer.get_status(hw["gpu"])
    backend = req.backend or st["recommended"]
    try:
        task = sd_installer.start_install(backend, settings["activeMirror"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"sdRuntime": task, "snapshot": _build_snapshot()}


@app.post("/api/audio-runtime/install")
async def api_install_audio_runtime(req: InstallRuntimeReq):
    audio_runtime.stop()
    settings = db.get_settings()
    backend = req.backend or "onnx-x64"
    task = audio_installer.start_install(backend, settings["activeMirror"])
    return {"audioRuntime": task, "snapshot": _build_snapshot()}


async def _ensure_vram_for_sd(target_sd: dict[str, Any]) -> list[str]:
    global _last_evicted_llm_id
    swapped: list[str] = []
    if sd_runtime.is_alive() and sd_runtime.active_model_name and sd_runtime.active_model_id != target_sd["id"]:
        swapped.append(sd_runtime.active_model_name)
        await asyncio.to_thread(sd_runtime.stop)
        await asyncio.sleep(0.35)

    hw = get_hardware_snapshot()
    free_gb = max(0.0, hw["vramTotalGb"] - hw["vramUsedGb"])
    need_gb = float(target_sd.get("vramGb") or 6.0)
    if runtime.is_alive() and free_gb < need_gb + 0.5:
        settings = db.get_settings()
        if not settings["smartModality"]:
            raise HTTPException(
                status_code=409,
                detail=f"当前显存剩余不足（约 {free_gb:.1f} GB），请先停止语言模型或开启「智能模态」",
            )
        _last_evicted_llm_id = runtime.active_model_id
        if runtime.active_model_name:
            swapped.append(runtime.active_model_name)
        await asyncio.to_thread(runtime.stop)
        await asyncio.sleep(0.4)
    return swapped


async def _ensure_vram_for_llm(target_llm: dict[str, Any], ctx_size: int) -> list[str]:
    global _last_evicted_llm_id
    swapped: list[str] = []
    if runtime.is_alive() and runtime.active_model_name and runtime.active_model_id != target_llm["id"]:
        swapped.append(runtime.active_model_name)

    hw = get_hardware_snapshot()
    free_gb = max(0.0, hw["vramTotalGb"] - hw["vramUsedGb"])
    est_need = float(target_llm.get("vramGb") or 6.0) + (0.95 if target_llm.get("sizeGb", 0) > 7 else 0.55) * (ctx_size / 16384.0)
    if sd_runtime.is_alive() and free_gb < est_need + 0.5:
        settings = db.get_settings()
        if not settings["smartModality"]:
            raise HTTPException(
                status_code=409,
                detail=f"当前图像/视频模型占用显存（剩余约 {free_gb:.1f} GB），请先停止对应模型或开启「智能模态」",
            )
        if sd_runtime.active_model_name:
            swapped.append(sd_runtime.active_model_name)
        await asyncio.to_thread(sd_runtime.stop)
        await asyncio.sleep(0.4)
    _last_evicted_llm_id = None
    return swapped


class StartModelReq(BaseModel):
    modelId: str


@app.post("/api/models/start")
async def api_start_model(req: StartModelReq):
    async with _swap_lock:
        settings = db.get_settings()
        discovered_llm = _all_llm_models(settings["downloadDir"])
        target_llm = next((m for m in discovered_llm if m["id"] == req.modelId), None)
        if target_llm:
            saved_ctx = db.get_model_ctx(target_llm["id"])
            ctx = saved_ctx or target_llm["defaultCtx"]
            db.set_setting("ctx_size", str(ctx))
            swapped = await _ensure_vram_for_llm(target_llm, ctx)
            try:
                await asyncio.to_thread(runtime.start, target_llm, ctx)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            db.increment_model_starts()
            return {"swapped": swapped, "ctxSize": ctx, "snapshot": _build_snapshot()}

        discovered_img = _all_image_models(settings["downloadDir"])
        target_img = next((m for m in discovered_img if m["id"] == req.modelId), None)
        if target_img:
            swapped = await _ensure_vram_for_sd(target_img)
            try:
                await asyncio.to_thread(sd_runtime.start, target_img)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            db.increment_model_starts()
            return {"swapped": swapped, "snapshot": _build_snapshot()}

        discovered_vid = _all_video_models(settings["downloadDir"])
        target_vid = next((m for m in discovered_vid if m["id"] == req.modelId), None)
        if target_vid:
            swapped = await _ensure_vram_for_sd(target_vid)
            try:
                await asyncio.to_thread(sd_runtime.start, target_vid)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            db.increment_model_starts()
            return {"swapped": swapped, "snapshot": _build_snapshot()}

        discovered_aud = _all_audio_models(settings["downloadDir"])
        target_aud = next((m for m in discovered_aud if m["id"] == req.modelId), None)
        if target_aud:
            try:
                audio_runtime.start(target_aud)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            db.increment_model_starts()
            return {"swapped": [], "snapshot": _build_snapshot()}

        raise HTTPException(status_code=404, detail="模型不存在")


class StopModelReq(BaseModel):
    category: str | None = None  # llm | image | video | audio | all
    modelId: str | None = None


@app.post("/api/models/stop")
async def api_stop_model(req: StopModelReq | None = None):
    global _last_evicted_llm_id
    cat = (req.category if req else None) or "all"
    mid = req.modelId if req else None
    if cat in ("llm", "all"):
        _last_evicted_llm_id = None
        await asyncio.to_thread(runtime.stop)
    if cat == "all":
        await asyncio.to_thread(sd_runtime.stop)
        audio_runtime.stop()
    elif cat in ("image", "video"):
        if not sd_runtime.active_category or sd_runtime.active_category == cat:
            await asyncio.to_thread(sd_runtime.stop)
    elif cat == "audio":
        audio_runtime.stop(mid)
    return {"snapshot": _build_snapshot()}


class ContextReq(BaseModel):
    ctxSize: int


@app.post("/api/models/context")
async def api_update_context(req: ContextReq):
    if req.ctxSize < 1024 or req.ctxSize > 262144:
        raise HTTPException(status_code=400, detail="上下文长度需在 1K – 256K 之间")
    db.set_setting("ctx_size", str(req.ctxSize))

    if runtime.is_alive() and runtime.active_model_id:
        db.set_model_ctx(runtime.active_model_id, req.ctxSize)
        settings = db.get_settings()
        discovered = _all_llm_models(settings["downloadDir"])
        target = next((m for m in discovered if m["id"] == runtime.active_model_id), None)
        if target:
            try:
                await asyncio.to_thread(runtime.start, target, req.ctxSize)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {"snapshot": _build_snapshot()}


class ThinkingReq(BaseModel):
    enabled: bool


@app.post("/api/models/thinking")
def api_toggle_thinking(req: ThinkingReq):
    db.set_setting("thinking", "1" if req.enabled else "0")
    return {"snapshot": _build_snapshot()}


@app.post("/api/models/benchmark")
async def api_benchmark():
    try:
        result = await asyncio.to_thread(runtime.benchmark)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.record_benchmark(
        result["modelId"],
        result["genTps"],
        result["prefillTps"],
        result["ttftMs"],
    )
    return {"result": result, "snapshot": _build_snapshot()}


class DownloadReq(BaseModel):
    category: str
    catalogId: str | None = None
    name: str | None = None
    repo: str | None = None
    file: str | None = None
    modelId: str | None = None


@app.get("/api/models/search")
async def api_search_models(q: str = "", category: str = "llm", offset: int = 0, limit: int = 15):
    settings = db.get_settings()
    hw = get_hardware_snapshot()
    return await asyncio.to_thread(
        search_models_paginated,
        category,
        q,
        settings["activeMirror"],
        hw["vramTotalGb"],
        offset,
        limit,
    )


@app.get("/api/models/quants")
async def api_model_quants(repo: str):
    if not repo or "/" not in repo:
        raise HTTPException(status_code=400, detail="无效的仓库名")
    settings = db.get_settings()
    quants = await asyncio.to_thread(list_repo_quants, repo.strip(), settings["activeMirror"])
    return {"repo": repo.strip(), "quants": quants}


class LocalScanReq(BaseModel):
    path: str
    category: str = "llm"


class LocalImportReq(BaseModel):
    items: list[dict[str, Any]]


@app.post("/api/models/local-scan")
async def api_local_scan(req: LocalScanReq):
    settings = db.get_settings()
    try:
        res = await asyncio.to_thread(
            scan_local_models, req.path, req.category, settings["downloadDir"]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    existing = _all_models_by_category(res["category"], settings["downloadDir"])
    existing_ids = {m["id"] for m in existing}
    existing_paths = {_model_path_key(m) for m in existing if _model_path_key(m)}
    for it in res["items"]:
        pk = _model_path_key(it)
        it["alreadyExists"] = (it["id"] in existing_ids) or (
            bool(pk) and pk in existing_paths
        )
    return res


@app.post("/api/models/local-import")
def api_local_import(req: LocalImportReq):
    if not req.items:
        raise HTTPException(status_code=400, detail="没有可导入的模型")
    settings = db.get_settings()
    imported_count = 0
    for raw in req.items:
        if not isinstance(raw, dict):
            continue
        cat = raw.get("category")
        mid = str(raw.get("id") or "")
        if cat not in FORMAT_HINTS:
            continue
        if not mid.startswith("imp-") or any(c in mid for c in ("/", "\\", "..")):
            continue
        if raw.get("ready") is False:
            continue
        if not is_imported_model_valid(raw):
            continue
        existing = _all_models_by_category(cat, settings["downloadDir"])
        existing_paths = {_model_path_key(m) for m in existing if _model_path_key(m)}
        pk = _model_path_key(raw)
        if pk and pk in existing_paths:
            continue
        clean = {k: v for k, v in raw.items() if k != "alreadyExists"}
        db.upsert_imported_model(clean)
        imported_count += 1
    return {"imported": imported_count, "snapshot": _build_snapshot()}


class QuickChatReq(BaseModel):
    messages: list[dict[str, Any]]
    thinking: bool | None = None


@app.post("/api/chat/stream")
async def api_quick_chat_stream(req: QuickChatReq):
    active_id = await _require_running_llm_or_restore()
    settings = db.get_settings()
    think_on = settings["thinking"] if req.thinking is None else bool(req.thinking)
    payload = {
        "model": active_id,
        "messages": req.messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": think_on},
    }

    t0 = time.perf_counter()
    client = httpx.AsyncClient(timeout=None, trust_env=False)
    up_req = client.build_request(
        "POST",
        f"{INTERNAL_BASE}/v1/chat/completions",
        headers={"Content-Type": "application/json"},
        json=payload,
    )
    upstream = await client.send(up_req, stream=True)
    if upstream.status_code != 200:
        err_bytes = await upstream.aread()
        await upstream.aclose()
        await client.aclose()
        raise HTTPException(
            status_code=upstream.status_code,
            detail=err_bytes.decode("utf-8", errors="replace")[:300],
        )

    async def stream_gen():
        first_ms: float | None = None
        acc_usage: dict[str, Any] = {}
        acc_timings: dict[str, Any] = {}
        try:
            async for line in upstream.aiter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    if first_ms is None:
                        first_ms = (time.perf_counter() - t0) * 1000.0
                    try:
                        parsed = json.loads(line[6:])
                        if isinstance(parsed.get("usage"), dict):
                            acc_usage.update(parsed["usage"])
                        if isinstance(parsed.get("timings"), dict):
                            acc_timings.update(parsed["timings"])
                    except Exception:
                        pass
                yield (line + "\n").encode("utf-8")
        finally:
            await upstream.aclose()
            await client.aclose()
            elapsed_s = time.perf_counter() - t0
            if acc_usage or acc_timings:
                try:
                    inp, ca, outp, gtps, ptps, ttft = _extract_usage_any(
                        {"usage": acc_usage, "timings": acc_timings},
                        elapsed_s,
                        first_ms or elapsed_s * 1000.0,
                    )
                    if inp + ca + outp > 0:
                        db.record_usage(active_id, None, inp, ca, outp, gtps, ptps, ttft)
                except Exception:
                    pass

    return StreamingResponse(stream_gen(), media_type="text/event-stream")


@app.post("/api/mirrors/ping")
async def api_ping_mirrors():
    mirrors = await asyncio.to_thread(probe_all_mirrors)
    return {"mirrors": mirrors, "snapshot": _build_snapshot()}


class GenerateImageReq(BaseModel):
    prompt: str
    size: str | None = None
    n: int = 1
    negative_prompt: str = ""
    steps: int | None = None
    cfg_scale: float | None = None
    seed: int | None = None
    model: str | None = None
    response_format: str = "b64_json"
    init_image: str | None = None
    ref_images: list[str] | None = None
    strength: float | None = None


async def _ensure_running_image_model(preferred_id: str | None = None) -> list[str]:
    async with _swap_lock:
        if sd_runtime.is_alive() and sd_runtime.active_category == "image":
            if not preferred_id or preferred_id in ("local", sd_runtime.active_model_id):
                return []
        settings = db.get_settings()
        imgs = _all_image_models(settings["downloadDir"])
        if not imgs:
            raise HTTPException(
                status_code=503,
                detail="尚未下载图像模型，请先在「模型 → 图像」页点击 + 下载并启用一个图像模型",
            )
        target = next((m for m in imgs if m["id"] == preferred_id), None) or imgs[0]
        swapped = await _ensure_vram_for_sd(target)
        try:
            await asyncio.to_thread(sd_runtime.start, target)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return swapped


@app.post("/api/images/generate")
async def api_quick_generate_image(req: GenerateImageReq):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="请输入生图提示词")
    swapped = await _ensure_running_image_model(req.model)
    try:
        res = await asyncio.to_thread(
            sd_runtime.generate,
            req.prompt.strip(),
            req.size,
            req.n,
            req.negative_prompt,
            req.steps,
            req.cfg_scale,
            req.seed,
            req.init_image,
            req.ref_images,
            req.strength,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {**res, "swapped": swapped, "snapshot": _build_snapshot()}


@app.get("/api/outputs/images/{filename}")
def api_get_output_image(filename: str):
    safe = Path(filename).name
    target = (IMAGES_OUT_DIR / safe).resolve()
    if not target.is_relative_to(IMAGES_OUT_DIR.resolve()) or not target.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(target, media_type="image/png")


class GenerateVideoReq(BaseModel):
    prompt: str
    width: int | None = None
    height: int | None = None
    video_frames: int | None = None
    fps: int | None = None
    negative_prompt: str = ""
    steps: int | None = None
    cfg_scale: float | None = None
    seed: int | None = None
    model: str | None = None
    output_format: str = "webm"
    init_image: str | None = None


async def _ensure_running_video_model(preferred_id: str | None = None) -> list[str]:
    async with _swap_lock:
        if sd_runtime.is_alive() and sd_runtime.active_category == "video":
            if not preferred_id or preferred_id in ("local", sd_runtime.active_model_id):
                return []
        settings = db.get_settings()
        vids = _all_video_models(settings["downloadDir"])
        if not vids:
            raise HTTPException(
                status_code=503,
                detail="尚未下载视频模型，请先在「模型 → 视频」页点击 + 下载一键视频包",
            )
        target = next((m for m in vids if m["id"] == preferred_id), None) or vids[0]
        swapped = await _ensure_vram_for_sd(target)
        try:
            await asyncio.to_thread(sd_runtime.start, target)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return swapped


@app.post("/api/videos/generate")
async def api_quick_generate_video(req: GenerateVideoReq):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="请输入视频提示词")
    swapped = await _ensure_running_video_model(req.model)
    try:
        res = await asyncio.to_thread(
            sd_runtime.generate_video,
            req.prompt.strip(),
            req.width,
            req.height,
            req.video_frames,
            req.fps,
            req.negative_prompt,
            req.steps,
            req.cfg_scale,
            req.seed,
            req.output_format,
            req.init_image,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {**res, "swapped": swapped, "snapshot": _build_snapshot()}


@app.get("/api/outputs/videos/{filename}")
def api_get_output_video(filename: str):
    safe = Path(filename).name
    target = (VIDEOS_OUT_DIR / safe).resolve()
    if not target.is_relative_to(VIDEOS_OUT_DIR.resolve()) or not target.is_file():
        raise HTTPException(status_code=404)
    ext = target.suffix.lower()
    media = {
        ".webm": "video/webm",
        ".mp4": "video/mp4",
        ".avi": "video/x-msvideo",
        ".webp": "image/webp",
    }.get(ext, "application/octet-stream")
    return FileResponse(target, media_type=media)


class SpeechReq(BaseModel):
    input: str | None = None
    text: str | None = None
    model: str | None = None
    voice: str | int | None = None
    sid: int = 0
    speed: float = 1.0


def _ensure_running_audio(subkind: str, preferred_id: str | None = None) -> None:
    cur = audio_runtime.active_tts if subkind == "tts" else audio_runtime.active_asr
    if cur and (not preferred_id or preferred_id in ("local", cur["id"])):
        return
    settings = db.get_settings()
    auds = [m for m in _all_audio_models(settings["downloadDir"]) if m.get("subkind") == subkind]
    if not auds:
        label = "语音合成 (TTS)" if subkind == "tts" else "语音识别 (ASR)"
        raise HTTPException(
            status_code=503,
            detail=f"尚未下载{label}模型，请先在「模型 → 语音」页点击 + 下载",
        )
    target = next((m for m in auds if m["id"] == preferred_id), None) or auds[0]
    try:
        audio_runtime.start(target)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _parse_sid(voice: str | int | None, sid: int = 0) -> int:
    if sid:
        return max(0, int(sid))
    if isinstance(voice, int):
        return max(0, voice)
    if isinstance(voice, str) and voice.strip().isdigit():
        return max(0, int(voice.strip()))
    return 0


@app.post("/api/audio/speech")
async def api_quick_audio_speech(req: SpeechReq):
    txt = (req.input or req.text or "").strip()
    if not txt:
        raise HTTPException(status_code=400, detail="请输入要合成的文本")
    _ensure_running_audio("tts", req.model)
    try:
        res = await asyncio.to_thread(audio_runtime.synthesize, txt, _parse_sid(req.voice, req.sid), req.speed)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {**res, "snapshot": _build_snapshot()}


@app.post("/api/audio/transcribe")
async def api_quick_audio_transcribe(
    file: UploadFile = File(...),
    model: str | None = Form(None),
):
    raw = await file.read(MAX_AUDIO_UPLOAD_BYTES + 1)
    if len(raw) > MAX_AUDIO_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="音频文件不能超过 100 MB")
    if not raw:
        raise HTTPException(status_code=400, detail="音频文件为空")
    _ensure_running_audio("asr", model)
    try:
        res = await asyncio.to_thread(audio_runtime.transcribe, raw, file.filename or "input.wav")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {**res, "snapshot": _build_snapshot()}


@app.get("/api/outputs/audio/{filename}")
def api_get_output_audio(filename: str):
    safe = Path(filename).name
    target = (AUDIO_OUT_DIR / safe).resolve()
    if not target.is_relative_to(AUDIO_OUT_DIR.resolve()) or not target.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(target, media_type="audio/wav")


@app.post("/api/models/download")
def api_download_model(req: DownloadReq):
    settings = db.get_settings()
    dest_dir = Path(settings["downloadDir"])
    mirror_id = settings["activeMirror"]

    if req.category == "image":
        bid = req.catalogId or req.modelId
        if bid and bid in IMAGE_BUNDLES_BY_ID:
            task = downloads.start_bundle_download(
                IMAGE_BUNDLES_BY_ID[bid], mirror_id, dest_dir, subdir="image"
            )
            return {"task": task, "snapshot": _build_snapshot()}
        raise HTTPException(
            status_code=400,
            detail="该仓库未预配一键包，请点击「详情」查看后将权重文件手动导入本地模型目录",
        )

    if req.category == "video":
        bid = req.catalogId or req.modelId
        if bid and bid in VIDEO_BUNDLES_BY_ID:
            task = downloads.start_bundle_download(
                VIDEO_BUNDLES_BY_ID[bid], mirror_id, dest_dir, subdir="video"
            )
            return {"task": task, "snapshot": _build_snapshot()}
        raise HTTPException(
            status_code=400,
            detail="该仓库未预配一键包，请点击「详情」查看后将权重文件手动导入本地模型目录",
        )

    if req.category == "audio":
        bid = req.catalogId or req.modelId
        if bid and bid in AUDIO_BUNDLES_BY_ID:
            task = downloads.start_archive_download(
                AUDIO_BUNDLES_BY_ID[bid], mirror_id, dest_dir
            )
            return {"task": task, "snapshot": _build_snapshot()}
        raise HTTPException(
            status_code=400,
            detail="该仓库未预配一键包，请点击「详情」查看后将语音模型目录手动导入本地模型目录",
        )

    if req.category != "llm":
        raise HTTPException(status_code=400, detail="未知模型分类")

    if req.repo and req.file:
        mid = req.modelId or req.catalogId or req.file.replace(".gguf", "").lower()
        name = req.name or mid
        task = downloads.start_gguf_download(mid, name, mirror_id, req.repo, req.file, dest_dir)
        return {"task": task, "snapshot": _build_snapshot()}

    if req.catalogId:
        item = next((x for x in MODEL_CATALOG["llm"] if x["id"] == req.catalogId), None)
        if not item:
            raise HTTPException(status_code=404, detail="未找到该预设模型")
        task = downloads.start_gguf_download(
            item["id"], item["name"], mirror_id, item["repo"], item["file"], dest_dir
        )
        return {"task": task, "snapshot": _build_snapshot()}

    raise HTTPException(status_code=400, detail="请从搜索结果或预设目录选择模型")


class CreateKeyReq(BaseModel):
    name: str = ""


class RenameKeyReq(BaseModel):
    name: str


@app.post("/api/keys")
def api_create_key(req: CreateKeyReq):
    item = db.create_key(req.name)
    return {"key": item, "snapshot": _build_snapshot()}


@app.patch("/api/keys/{key_id}")
def api_rename_key(key_id: str, req: RenameKeyReq):
    clean = req.name.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="名称不能为空")
    db.rename_key(key_id, clean)
    return {"snapshot": _build_snapshot()}


@app.post("/api/keys/{key_id}/toggle")
def api_toggle_key(key_id: str):
    db.toggle_key(key_id)
    return {"snapshot": _build_snapshot()}


@app.delete("/api/keys/{key_id}")
def api_delete_key(key_id: str):
    db.delete_key(key_id)
    return {"snapshot": _build_snapshot()}


class SettingsPatch(BaseModel):
    smartModality: bool | None = None
    allowLan: bool | None = None
    minimizeToTray: bool | None = None
    activeMirror: str | None = None
    downloadDir: str | None = None
    themeMode: str | None = None
    themePalette: str | None = None
    themeCustomBg: str | None = None
    themeCustomAccent: str | None = None


@app.post("/api/settings")
def api_update_settings(patch: SettingsPatch):
    if patch.smartModality is not None:
        db.set_setting("smart_modality", "1" if patch.smartModality else "0")
    if patch.allowLan is not None:
        db.set_setting("allow_lan", "1" if patch.allowLan else "0")
    if patch.minimizeToTray is not None:
        db.set_setting("minimize_to_tray", "1" if patch.minimizeToTray else "0")
    if patch.activeMirror is not None:
        db.set_setting("active_mirror", patch.activeMirror)
    if patch.downloadDir is not None:
        clean = patch.downloadDir.strip() or DEFAULT_DOWNLOAD_DIR
        db.set_setting("download_dir", clean)
    if patch.themeMode in ("light", "dark"):
        db.set_setting("theme_mode", patch.themeMode)
    if patch.themePalette is not None:
        db.set_setting("theme_palette", patch.themePalette.strip() or "ice")
    if patch.themeCustomBg is not None:
        db.set_setting("theme_custom_bg", patch.themeCustomBg.strip())
    if patch.themeCustomAccent is not None:
        db.set_setting("theme_custom_accent", patch.themeCustomAccent.strip())
    return {"snapshot": _build_snapshot()}


# ---------------- Multi-Protocol AI Gateway (/v1/*) ----------------


def _extract_api_key(request: Request) -> str:
    # Support OpenAI (Bearer), Anthropic/CC (x-api-key), Azure/misc (api-key, x-goog-api-key, ?key=)
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    for hdr in ("x-api-key", "api-key", "x-goog-api-key"):
        val = (request.headers.get(hdr) or "").strip()
        if val:
            return val
    return (request.query_params.get("key") or "").strip()


def _authenticate_v1(request: Request) -> dict[str, Any]:
    token = _extract_api_key(request)
    if not token:
        raise HTTPException(
            status_code=401,
            detail={"error": {"message": "Missing API key (Bearer or x-api-key)", "type": "authentication_error"}},
        )
    key_info = db.validate_key(token)
    if not key_info:
        raise HTTPException(
            status_code=401,
            detail={"error": {"message": "Invalid or paused API key", "type": "authentication_error"}},
        )
    return key_info


def _require_running_llm() -> str:
    if not runtime.is_alive() or not runtime.active_model_id:
        raise HTTPException(
            status_code=503,
            detail={
                "error": {
                    "message": f"当前没有运行中的本地语言模型，请先在 {APP_NAME}（http://127.0.0.1:8787）启用一个模型。",
                    "type": "service_unavailable",
                }
            },
        )
    return runtime.active_model_id


async def _require_running_llm_or_restore() -> str:
    global _last_evicted_llm_id
    if runtime.is_alive() and runtime.active_model_id:
        return runtime.active_model_id
    async with _swap_lock:
        if runtime.is_alive() and runtime.active_model_id:
            return runtime.active_model_id
        settings = db.get_settings()
        if settings["smartModality"] and _last_evicted_llm_id:
            discovered = _all_llm_models(settings["downloadDir"])
            target = next((m for m in discovered if m["id"] == _last_evicted_llm_id), None)
            if target:
                saved_ctx = db.get_model_ctx(target["id"])
                ctx = saved_ctx or target["defaultCtx"]
                await _ensure_vram_for_llm(target, ctx)
                await asyncio.to_thread(runtime.start, target, ctx)
                _last_evicted_llm_id = None
                return target["id"]
    return _require_running_llm()


@app.get("/v1/models")
def v1_models(request: Request):
    if _extract_api_key(request):
        _authenticate_v1(request)
    # Expose ONLY the single unified workstation model "local"
    return {
        "object": "list",
        "data": [
            {
                "id": "local",
                "object": "model",
                "created": int(time.time()),
                "owned_by": "llm-studio",
            }
        ],
    }


@app.get("/v1/models/{model_id:path}")
def v1_get_model(model_id: str, request: Request):
    if _extract_api_key(request):
        _authenticate_v1(request)
    return {
        "id": "local",
        "object": "model",
        "created": int(time.time()),
        "owned_by": "llm-studio",
    }


def _extract_usage_any(
    obj: dict[str, Any], elapsed_s: float, ttft_ms: float
) -> tuple[int, int, int, float, float, float]:
    """Parse usage & timings from OpenAI Chat, Anthropic Messages, or OpenAI Responses payloads."""
    usage = obj.get("usage") or {}
    if not usage and isinstance(obj.get("response"), dict):
        usage = obj["response"].get("usage") or {}
    if not usage and isinstance(obj.get("message"), dict):
        usage = obj["message"].get("usage") or {}
    timings = obj.get("timings") or {}

    if "prompt_tokens" in usage:
        # OpenAI Chat Completions format
        prompt_total = int(usage.get("prompt_tokens") or 0)
        details = usage.get("prompt_tokens_details") or {}
        cache_tokens = int(details.get("cached_tokens") or timings.get("cache_n") or 0)
        input_tokens = max(0, prompt_total - cache_tokens)
        output_tokens = int(usage.get("completion_tokens") or timings.get("predicted_n") or 0)
    else:
        # Anthropic Messages or OpenAI Responses format
        details = usage.get("input_tokens_details") or {}
        cache_tokens = int(
            usage.get("cache_read_input_tokens")
            or details.get("cached_tokens")
            or timings.get("cache_n")
            or 0
        )
        raw_inp = int(usage.get("input_tokens") or 0)
        # In Anthropic, input_tokens is uncached; in OpenAI Responses, input_tokens includes cached
        if "cache_read_input_tokens" in usage:
            input_tokens = raw_inp
        else:
            input_tokens = max(0, raw_inp - cache_tokens)
        output_tokens = int(usage.get("output_tokens") or timings.get("predicted_n") or 0)

    gen_tps = float(timings.get("predicted_per_second") or 0.0)
    prefill_tps = float(timings.get("prompt_per_second") or 0.0)
    prompt_ms = float(timings.get("prompt_ms") or ttft_ms)

    if gen_tps <= 0 and output_tokens > 0 and elapsed_s > 0:
        gen_tps = output_tokens / elapsed_s
    return input_tokens, cache_tokens, output_tokens, gen_tps, prefill_tps, prompt_ms


def _extract_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                txt = item.get("text")
                if isinstance(txt, str) and txt:
                    parts.append(txt)
        return "\n\n".join(parts)
    return ""


def _sanitize_payload(body: dict[str, Any], protocol: str, thinking_default: bool) -> dict[str, Any]:
    """Normalize multi-system messages & thinking controls across Claude Code, Codex & OpenAI clients."""
    if protocol == "anthropic":
        sys_parts: list[str] = []
        raw_sys = body.get("system")
        if raw_sys is not None:
            t = _extract_text_content(raw_sys).strip()
            if t:
                sys_parts.append(t)

        cleaned_msgs = []
        for msg in body.get("messages") or []:
            if not isinstance(msg, dict):
                continue
            role = msg.get("role")
            if role in ("system", "developer"):
                t = _extract_text_content(msg.get("content")).strip()
                if t:
                    sys_parts.append(t)
            else:
                cleaned_msgs.append(msg)

        body["messages"] = cleaned_msgs
        if sys_parts:
            body["system"] = "\n\n".join(sys_parts)
        else:
            body.pop("system", None)

        # Normalize thinking toggle for llama-server (chat_template_kwargs controls Qwen3/3.5 reliably)
        ctk = body.get("chat_template_kwargs")
        if not isinstance(ctk, dict):
            ctk = {}
        raw_thinking = body.get("thinking")
        if isinstance(raw_thinking, dict):
            t_type = raw_thinking.get("type")
            if t_type == "disabled":
                ctk.setdefault("enable_thinking", False)
                body.pop("thinking", None)
            elif t_type == "adaptive":
                # Newer Claude Code sends type="adaptive"; map to panel setting cleanly
                ctk.setdefault("enable_thinking", thinking_default)
                body.pop("thinking", None)
            elif t_type == "enabled":
                ctk.setdefault("enable_thinking", True)
        else:
            ctk.setdefault("enable_thinking", thinking_default)
        body["chat_template_kwargs"] = ctk

    elif protocol == "openai_chat":
        sys_parts = []
        other_msgs = []
        for msg in body.get("messages") or []:
            if not isinstance(msg, dict):
                continue
            if msg.get("role") in ("system", "developer"):
                t = _extract_text_content(msg.get("content")).strip()
                if t:
                    sys_parts.append(t)
            else:
                other_msgs.append(msg)
        if sys_parts:
            body["messages"] = [{"role": "system", "content": "\n\n".join(sys_parts)}] + other_msgs
        else:
            body["messages"] = other_msgs

        # OpenAI o1/o3/GPT-5 SDK max_completion_tokens compatibility
        if "max_completion_tokens" in body:
            mct = body.pop("max_completion_tokens")
            if mct is not None and "max_tokens" not in body:
                body["max_tokens"] = mct

        ctk = body.get("chat_template_kwargs")
        if not isinstance(ctk, dict):
            ctk = {}

        # Unwrap nested extra_body if client forwarded it verbatim
        extra = body.pop("extra_body", None)
        if isinstance(extra, dict):
            if "enable_thinking" in extra:
                ctk["enable_thinking"] = bool(extra["enable_thinking"])
            if isinstance(extra.get("chat_template_kwargs"), dict):
                ctk.update(extra["chat_template_kwargs"])

        # Alibaba DashScope / Qwen / DeepSeek top-level enable_thinking
        if "enable_thinking" in body:
            ctk["enable_thinking"] = bool(body.pop("enable_thinking"))

        # Zhipu GLM / Volcengine Doubao / Anthropic-style thinking dict on chat/completions
        raw_thinking = body.pop("thinking", None)
        if isinstance(raw_thinking, dict):
            t_type = str(raw_thinking.get("type") or "").lower()
            if t_type == "disabled":
                ctk["enable_thinking"] = False
            elif t_type == "enabled":
                ctk["enable_thinking"] = True
            elif t_type in ("auto", "adaptive"):
                ctk.setdefault("enable_thinking", thinking_default)
        elif isinstance(raw_thinking, bool):
            ctk["enable_thinking"] = raw_thinking

        # OpenAI / xAI / DeepSeek reasoning_effort compatibility
        raw_effort = body.get("reasoning_effort")
        if isinstance(raw_effort, str) and "enable_thinking" not in ctk:
            eff = raw_effort.lower()
            if eff in ("none", "off", "false", "0"):
                ctk["enable_thinking"] = False
            elif eff in ("minimal", "low", "medium", "high", "xhigh"):
                ctk["enable_thinking"] = True

        ctk.setdefault("enable_thinking", thinking_default)
        body["chat_template_kwargs"] = ctk

    elif protocol == "openai_responses":
        if "reasoning" not in body and not thinking_default:
            body["reasoning"] = {"effort": "none"}

    return body


async def _proxy_llm_post(
    request: Request,
    upstream_path: str,
    protocol: str,
) -> Any:
    key_info = _authenticate_v1(request)
    active_id = await _require_running_llm_or_restore()
    body = await request.json()
    settings = db.get_settings()

    # Single-active tolerant routing
    body["model"] = active_id
    body = _sanitize_payload(body, protocol, settings["thinking"])

    is_stream = bool(body.get("stream", False))
    if is_stream and protocol == "openai_chat":
        so = body.get("stream_options")
        if not isinstance(so, dict):
            so = {}
        so.setdefault("include_usage", True)
        body["stream_options"] = so

    forward_headers = {"Content-Type": "application/json"}
    if protocol == "anthropic":
        forward_headers["anthropic-version"] = request.headers.get("anthropic-version", "2023-06-01")
        if request.headers.get("anthropic-beta"):
            forward_headers["anthropic-beta"] = request.headers["anthropic-beta"]

    t0 = time.perf_counter()

    if not is_stream:
        async with httpx.AsyncClient(timeout=300.0, trust_env=False) as client:
            upstream = await client.post(
                f"{INTERNAL_BASE}{upstream_path}",
                headers=forward_headers,
                json=body,
            )
        elapsed_s = time.perf_counter() - t0
        try:
            data = upstream.json()
        except Exception:
            if upstream.status_code >= 400:
                _log_gateway("ERR", upstream_path, upstream.status_code, elapsed_s * 1000, upstream.text[:240])
            return JSONResponse(status_code=upstream.status_code, content={"error": upstream.text})

        if upstream.status_code >= 400:
            roles = [m.get("role") for m in (body.get("messages") or []) if isinstance(m, dict)]
            _log_gateway("ERR", upstream_path, upstream.status_code, elapsed_s * 1000, f"roles={roles} err={str(data)[:240]}")
        elif upstream.status_code == 200:
            try:
                inp, ca, outp, gtps, ptps, ttft = _extract_usage_any(
                    data, elapsed_s, elapsed_s * 1000.0
                )
                if inp + ca + outp > 0:
                    db.record_usage(active_id, key_info["id"], inp, ca, outp, gtps, ptps, ttft)
            except Exception:
                pass
        return JSONResponse(status_code=upstream.status_code, content=data)

    # Streaming SSE pass-through with upfront status check + usage capture across all protocols
    client = httpx.AsyncClient(timeout=None, trust_env=False)
    req = client.build_request(
        "POST",
        f"{INTERNAL_BASE}{upstream_path}",
        headers=forward_headers,
        json=body,
    )
    upstream = await client.send(req, stream=True)
    if upstream.status_code != 200:
        err_bytes = await upstream.aread()
        await upstream.aclose()
        await client.aclose()
        err_str = err_bytes.decode("utf-8", errors="replace")
        roles = [m.get("role") for m in (body.get("messages") or []) if isinstance(m, dict)]
        _log_gateway("ERR-SSE", upstream_path, upstream.status_code, (time.perf_counter() - t0) * 1000, f"roles={roles} err={err_str[:240]}")
        try:
            err_content = json.loads(err_str)
        except Exception:
            err_content = {"error": {"message": err_str}}
        return JSONResponse(status_code=upstream.status_code, content=err_content)

    async def event_stream():
        first_token_ms: float | None = None
        acc_usage: dict[str, Any] = {}
        acc_timings: dict[str, Any] = {}
        try:
            async for line in upstream.aiter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    if first_token_ms is None:
                        first_token_ms = (time.perf_counter() - t0) * 1000.0
                    try:
                        parsed = json.loads(line[6:])
                        if isinstance(parsed.get("usage"), dict):
                            acc_usage.update(parsed["usage"])
                        if isinstance(parsed.get("message"), dict) and isinstance(
                            parsed["message"].get("usage"), dict
                        ):
                            acc_usage.update(parsed["message"]["usage"])
                        if isinstance(parsed.get("response"), dict) and isinstance(
                            parsed["response"].get("usage"), dict
                        ):
                            acc_usage.update(parsed["response"]["usage"])
                        if isinstance(parsed.get("timings"), dict):
                            acc_timings.update(parsed["timings"])
                    except Exception:
                        pass
                yield (line + "\n").encode("utf-8")
        finally:
            await upstream.aclose()
            await client.aclose()
            elapsed_s = time.perf_counter() - t0
            if acc_usage or acc_timings:
                try:
                    inp, ca, outp, gtps, ptps, ttft = _extract_usage_any(
                        {"usage": acc_usage, "timings": acc_timings},
                        elapsed_s,
                        first_token_ms or elapsed_s * 1000.0,
                    )
                    if inp + ca + outp > 0:
                        db.record_usage(active_id, key_info["id"], inp, ca, outp, gtps, ptps, ttft)
                except Exception:
                    pass

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/v1/chat/completions")
async def v1_chat_completions(request: Request):
    return await _proxy_llm_post(request, "/v1/chat/completions", "openai_chat")


@app.post("/v1/messages")
async def v1_anthropic_messages(request: Request):
    return await _proxy_llm_post(request, "/v1/messages", "anthropic")


@app.post("/v1/messages/count_tokens")
async def v1_anthropic_count_tokens(request: Request):
    _authenticate_v1(request)
    active_id = await _require_running_llm_or_restore()
    body = await request.json()
    body["model"] = active_id
    body = _sanitize_payload(body, "anthropic", False)
    body.pop("chat_template_kwargs", None)
    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        upstream = await client.post(
            f"{INTERNAL_BASE}/v1/messages/count_tokens",
            headers={"anthropic-version": request.headers.get("anthropic-version", "2023-06-01")},
            json=body,
        )
    return JSONResponse(status_code=upstream.status_code, content=upstream.json())


@app.post("/v1/responses")
async def v1_openai_responses(request: Request):
    return await _proxy_llm_post(request, "/v1/responses", "openai_responses")


@app.post("/v1/completions")
async def v1_openai_completions(request: Request):
    return await _proxy_llm_post(request, "/v1/completions", "openai_chat")


@app.post("/v1/embeddings")
async def v1_openai_embeddings(request: Request):
    _authenticate_v1(request)
    active_id = await _require_running_llm_or_restore()
    body = await request.json()
    body["model"] = active_id
    async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
        upstream = await client.post(f"{INTERNAL_BASE}/v1/embeddings", json=body)
    return JSONResponse(status_code=upstream.status_code, content=upstream.json())


@app.post("/v1/images/generations")
async def v1_images_generations(request: Request):
    _authenticate_v1(request)
    body = await request.json()
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(
            status_code=400,
            detail={"error": {"message": "prompt is required", "type": "invalid_request_error"}},
        )
    req_model = body.get("model")
    pref_id = None if (not req_model or req_model in ("local", "dall-e-3", "gpt-image-1")) else str(req_model)
    await _ensure_running_image_model(pref_id)

    size = body.get("size")
    n = int(body.get("n") or 1)
    neg = str(body.get("negative_prompt") or "")
    steps = body.get("steps")
    cfg = body.get("cfg_scale")
    seed = body.get("seed")
    init_image = body.get("init_image")
    ref_images = body.get("ref_images")
    strength = body.get("strength")
    fmt = str(body.get("response_format") or "b64_json").lower()

    try:
        res = await asyncio.to_thread(
            sd_runtime.generate, prompt, size, n, neg, steps, cfg, seed, init_image, ref_images, strength
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": {"message": str(exc), "type": "server_error"}},
        ) from exc

    base_host = str(request.base_url).rstrip("/")
    data_out = []
    for item in res["data"]:
        if fmt == "url" and item.get("url"):
            data_out.append({"url": f"{base_host}{item['url']}"})
        else:
            data_out.append({"b64_json": item.get("b64_json", "")})
    return {"created": res["created"], "data": data_out}


@app.post("/v1/videos/generations")
async def v1_videos_generations(request: Request):
    _authenticate_v1(request)
    body = await request.json()
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(
            status_code=400,
            detail={"error": {"message": "prompt is required", "type": "invalid_request_error"}},
        )
    req_model = body.get("model")
    pref_id = None if (not req_model or req_model in ("local", "sora", "wan")) else str(req_model)
    await _ensure_running_video_model(pref_id)

    width = body.get("width")
    height = body.get("height")
    if (not width or not height) and isinstance(body.get("size"), str) and "x" in body["size"]:
        parts = body["size"].lower().split("x", 1)
        try:
            width, height = int(parts[0]), int(parts[1])
        except ValueError:
            pass
    vframes = body.get("video_frames") or body.get("frames")
    fps = body.get("fps")
    neg = str(body.get("negative_prompt") or "")
    steps = body.get("steps")
    cfg = body.get("cfg_scale")
    seed = body.get("seed")
    init_image = body.get("init_image")
    out_fmt = str(body.get("output_format") or "webm").lower()
    resp_fmt = str(body.get("response_format") or "url").lower()

    try:
        res = await asyncio.to_thread(
            sd_runtime.generate_video,
            prompt,
            width,
            height,
            vframes,
            fps,
            neg,
            steps,
            cfg,
            seed,
            out_fmt,
            init_image,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": {"message": str(exc), "type": "server_error"}},
        ) from exc

    base_host = str(request.base_url).rstrip("/")
    data_out = []
    for item in res["data"]:
        if resp_fmt == "b64_json":
            data_out.append({"b64_json": item.get("b64_json", ""), "mime_type": item.get("mimeType")})
        else:
            data_out.append({"url": f"{base_host}{item['url']}", "mime_type": item.get("mimeType")})
    return {"created": res["created"], "model": res["model"], "data": data_out}


@app.post("/v1/audio/speech")
async def v1_audio_speech(request: Request):
    _authenticate_v1(request)
    body = await request.json()
    txt = str(body.get("input") or body.get("text") or "").strip()
    if not txt:
        raise HTTPException(
            status_code=400,
            detail={"error": {"message": "input is required", "type": "invalid_request_error"}},
        )
    req_model = body.get("model")
    pref_id = None if (not req_model or req_model in ("local", "tts-1", "tts-1-hd", "gpt-4o-mini-tts")) else str(req_model)
    _ensure_running_audio("tts", pref_id)
    sid = _parse_sid(body.get("voice"), int(body.get("sid") or 0))
    speed = float(body.get("speed") or 1.0)
    try:
        res = await asyncio.to_thread(audio_runtime.synthesize, txt, sid, speed)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": {"message": str(exc), "type": "server_error"}},
        ) from exc
    return FileResponse(res["path"], media_type="audio/wav", filename=res["filename"])


@app.post("/v1/audio/transcriptions")
async def v1_audio_transcriptions(
    request: Request,
    file: UploadFile = File(...),
    model: str = Form("local"),
):
    _authenticate_v1(request)
    raw = await file.read(MAX_AUDIO_UPLOAD_BYTES + 1)
    if len(raw) > MAX_AUDIO_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail={"error": {"message": "file exceeds 100 MB limit", "type": "invalid_request_error"}},
        )
    if not raw:
        raise HTTPException(
            status_code=400,
            detail={"error": {"message": "file is empty", "type": "invalid_request_error"}},
        )
    pref_id = None if model in ("local", "whisper-1", "gpt-4o-transcribe") else model
    _ensure_running_audio("asr", pref_id)
    try:
        res = await asyncio.to_thread(audio_runtime.transcribe, raw, file.filename or "audio.wav")
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": {"message": str(exc), "type": "server_error"}},
        ) from exc
    return {"text": res["text"]}


@app.api_route("/api/hello", methods=["GET", "HEAD"])
@app.api_route("/v1/api/hello", methods=["GET", "HEAD"])
async def claude_code_hello():
    return {"ok": True}


@app.post("/api/event_logging/batch")
@app.post("/v1/event_logging/batch")
async def claude_code_telemetry_noop():
    return {"ok": True}


# ---------------- Google Gemini API Compatibility (/v1beta/models/*) ----------------


def _authenticate_optional_local(request: Request) -> dict[str, Any] | None:
    """Allow keyless loopback requests for local-first protocols (Ollama), while validating keys whenever supplied."""
    token = _extract_api_key(request)
    if token:
        return _authenticate_v1(request)
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1", "localhost", "testclient"):
        return None
    return _authenticate_v1(request)


@app.get("/v1beta/models")
def gemini_list_models(request: Request):
    if _extract_api_key(request):
        _authenticate_v1(request)
    settings = db.get_settings()
    ctx = runtime.active_ctx_size if runtime.get_running_ids() else settings["ctxSize"]
    return gemini_models_list(ctx)


@app.get("/v1beta/models/{model_id:path}")
def gemini_get_model(model_id: str, request: Request):
    if _extract_api_key(request):
        _authenticate_v1(request)
    settings = db.get_settings()
    ctx = runtime.active_ctx_size if runtime.get_running_ids() else settings["ctxSize"]
    return gemini_model_info(model_id, ctx)


async def _handle_gemini_action(model_and_action: str, request: Request) -> Any:
    if ":" not in model_and_action:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": 404, "message": "Unsupported Gemini model endpoint", "status": "NOT_FOUND"}},
        )
    req_model, action = model_and_action.rsplit(":", 1)
    key_info = _authenticate_v1(request)
    active_id = await _require_running_llm_or_restore()
    body = await request.json()
    settings = db.get_settings()

    if action == "countTokens":
        oai_payload = gemini_request_to_openai(body, active_id, False, stream=False)
        approx_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in oai_payload.get("messages") or [])
        return {"totalTokens": max(1, approx_chars // 3)}

    if action == "embedContent":
        content = body.get("content") or {}
        parts = content.get("parts") or []
        txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
        async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
            upstream = await client.post(
                f"{INTERNAL_BASE}/v1/embeddings",
                json={"model": active_id, "input": txt},
            )
        if upstream.status_code != 200:
            return JSONResponse(status_code=upstream.status_code, content={"error": {"message": upstream.text}})
        emb_data = upstream.json()
        vec = ((emb_data.get("data") or [{}])[0]).get("embedding") or []
        return {"embedding": {"values": vec}}

    if action not in ("generateContent", "streamGenerateContent"):
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": 400, "message": f"Unsupported action: {action}", "status": "INVALID_ARGUMENT"}},
        )

    is_stream = action == "streamGenerateContent"
    oai_body = gemini_request_to_openai(body, active_id, settings["thinking"], stream=is_stream)
    t0 = time.perf_counter()

    if not is_stream:
        async with httpx.AsyncClient(timeout=300.0, trust_env=False) as client:
            upstream = await client.post(f"{INTERNAL_BASE}/v1/chat/completions", json=oai_body)
        elapsed_s = time.perf_counter() - t0
        if upstream.status_code != 200:
            return JSONResponse(status_code=upstream.status_code, content={"error": {"message": upstream.text}})
        data = upstream.json()
        try:
            inp, ca, outp, gtps, ptps, ttft = _extract_usage_any(data, elapsed_s, elapsed_s * 1000.0)
            if inp + ca + outp > 0:
                db.record_usage(active_id, key_info["id"], inp, ca, outp, gtps, ptps, ttft)
        except Exception:
            pass
        return JSONResponse(content=openai_response_to_gemini(data, req_model or "local"))

    alt_sse = (request.query_params.get("alt") or "").lower() == "sse"
    client = httpx.AsyncClient(timeout=None, trust_env=False)
    up_req = client.build_request("POST", f"{INTERNAL_BASE}/v1/chat/completions", json=oai_body)
    upstream = await client.send(up_req, stream=True)
    if upstream.status_code != 200:
        err_bytes = await upstream.aread()
        await upstream.aclose()
        await client.aclose()
        return JSONResponse(
            status_code=upstream.status_code,
            content={"error": {"message": err_bytes.decode("utf-8", errors="replace")}},
        )

    async def gemini_stream():
        first_ms: float | None = None
        acc_usage: dict[str, Any] = {}
        acc_timings: dict[str, Any] = {}
        tc_buf: dict[int, dict[str, str]] = {}
        emitted_any = False
        try:
            if not alt_sse:
                yield b"["
            async for line in upstream.aiter_lines():
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                if first_ms is None:
                    first_ms = (time.perf_counter() - t0) * 1000.0
                try:
                    parsed = json.loads(line[6:])
                except Exception:
                    continue
                if isinstance(parsed.get("usage"), dict):
                    acc_usage.update(parsed["usage"])
                if isinstance(parsed.get("timings"), dict):
                    acc_timings.update(parsed["timings"])
                gem = openai_chunk_to_gemini(parsed, req_model or "local", tc_buf)
                if gem is None:
                    continue
                payload = json.dumps(gem, ensure_ascii=False)
                if alt_sse:
                    yield f"data: {payload}\n\n".encode("utf-8")
                else:
                    prefix = ",\n" if emitted_any else ""
                    yield f"{prefix}{payload}".encode("utf-8")
                emitted_any = True
            if not alt_sse:
                yield b"]"
        finally:
            await upstream.aclose()
            await client.aclose()
            elapsed_s = time.perf_counter() - t0
            if acc_usage or acc_timings:
                try:
                    inp, ca, outp, gtps, ptps, ttft = _extract_usage_any(
                        {"usage": acc_usage, "timings": acc_timings},
                        elapsed_s,
                        first_ms or elapsed_s * 1000.0,
                    )
                    if inp + ca + outp > 0:
                        db.record_usage(active_id, key_info["id"], inp, ca, outp, gtps, ptps, ttft)
                except Exception:
                    pass

    return StreamingResponse(
        gemini_stream(),
        media_type="text/event-stream" if alt_sse else "application/json",
    )


@app.post("/v1beta/models/{model_and_action:path}")
async def gemini_v1beta_action(model_and_action: str, request: Request):
    return await _handle_gemini_action(model_and_action, request)


@app.post("/v1/models/{model_and_action:path}")
async def gemini_v1_action(model_and_action: str, request: Request):
    return await _handle_gemini_action(model_and_action, request)


# ---------------- Ollama Native API Compatibility (/api/*) ----------------


@app.get("/api/version")
def ollama_version():
    return {"version": f"{APP_VERSION}-llm-studio"}


@app.get("/api/tags")
def ollama_tags(request: Request):
    _authenticate_optional_local(request)
    settings = db.get_settings()
    llms = _all_llm_models(settings["downloadDir"])
    return ollama_tags_payload(llms)


@app.get("/api/ps")
def ollama_ps(request: Request):
    _authenticate_optional_local(request)
    settings = db.get_settings()
    running = None
    if runtime.is_alive() and runtime.active_model_id:
        llms = _all_llm_models(settings["downloadDir"])
        running = next((m for m in llms if m["id"] == runtime.active_model_id), None)
    ctx = runtime.active_ctx_size if running else settings["ctxSize"]
    return ollama_ps_payload(running, ctx)


@app.post("/api/show")
async def ollama_show(request: Request):
    _authenticate_optional_local(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    settings = db.get_settings()
    ctx = runtime.active_ctx_size if runtime.get_running_ids() else settings["ctxSize"]
    name = str(body.get("model") or body.get("name") or runtime.active_model_name or "local")
    return ollama_show_payload(name, ctx)


async def _proxy_ollama_llm(request: Request, is_chat: bool) -> Any:
    key_info = _authenticate_optional_local(request)
    active_id = await _require_running_llm_or_restore()
    body = await request.json()
    settings = db.get_settings()
    req_model = str(body.get("model") or "local")
    oai_body = (
        ollama_chat_to_openai(body, active_id, settings["thinking"])
        if is_chat
        else ollama_generate_to_openai(body, active_id, settings["thinking"])
    )
    is_stream = bool(oai_body.get("stream", True))
    t0 = time.perf_counter()
    t0_ns = time.perf_counter_ns()

    if not is_stream:
        async with httpx.AsyncClient(timeout=300.0, trust_env=False) as client:
            upstream = await client.post(f"{INTERNAL_BASE}/v1/chat/completions", json=oai_body)
        elapsed_s = time.perf_counter() - t0
        elapsed_ns = max(1, time.perf_counter_ns() - t0_ns)
        if upstream.status_code != 200:
            return JSONResponse(status_code=upstream.status_code, content={"error": upstream.text})
        data = upstream.json()
        try:
            inp, ca, outp, gtps, ptps, ttft = _extract_usage_any(data, elapsed_s, elapsed_s * 1000.0)
            if inp + ca + outp > 0:
                db.record_usage(active_id, key_info["id"] if key_info else None, inp, ca, outp, gtps, ptps, ttft)
        except Exception:
            pass
        return JSONResponse(content=openai_response_to_ollama(data, req_model, is_chat, elapsed_ns))

    client = httpx.AsyncClient(timeout=None, trust_env=False)
    up_req = client.build_request("POST", f"{INTERNAL_BASE}/v1/chat/completions", json=oai_body)
    upstream = await client.send(up_req, stream=True)
    if upstream.status_code != 200:
        err_bytes = await upstream.aread()
        await upstream.aclose()
        await client.aclose()
        return JSONResponse(
            status_code=upstream.status_code,
            content={"error": err_bytes.decode("utf-8", errors="replace")},
        )

    async def ollama_ndjson_stream():
        first_ms: float | None = None
        acc_usage: dict[str, Any] = {}
        acc_timings: dict[str, Any] = {}
        tc_buf: dict[int, dict[str, str]] = {}
        last_finish = "stop"
        try:
            async for line in upstream.aiter_lines():
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                if first_ms is None:
                    first_ms = (time.perf_counter() - t0) * 1000.0
                try:
                    parsed = json.loads(line[6:])
                except Exception:
                    continue
                if isinstance(parsed.get("usage"), dict):
                    acc_usage.update(parsed["usage"])
                if isinstance(parsed.get("timings"), dict):
                    acc_timings.update(parsed["timings"])
                choices = parsed.get("choices") or []
                if choices:
                    ch = choices[0]
                    delta = ch.get("delta") or {}
                    if ch.get("finish_reason"):
                        last_finish = str(ch["finish_reason"])
                    for tc in delta.get("tool_calls") or []:
                        tidx = int(tc.get("index") or 0)
                        entry = tc_buf.setdefault(tidx, {"name": "", "arguments": ""})
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["arguments"] += str(fn["arguments"])
                    content = delta.get("content") or ""
                    thinking = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    if content or thinking:
                        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                        if is_chat:
                            m_out: dict[str, Any] = {"role": "assistant", "content": content}
                            if thinking:
                                m_out["thinking"] = thinking
                            chunk_obj = {"model": req_model, "created_at": now_iso, "message": m_out, "done": False}
                        else:
                            chunk_obj = {"model": req_model, "created_at": now_iso, "response": content, "done": False}
                            if thinking:
                                chunk_obj["thinking"] = thinking
                        yield (json.dumps(chunk_obj, ensure_ascii=False) + "\n").encode("utf-8")

            # Emit single final done=True NDJSON summary with real token counts & tool calls
            elapsed_ns = max(1, time.perf_counter_ns() - t0_ns)
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            done_obj: dict[str, Any] = {
                "model": req_model,
                "created_at": now_iso,
                "done": True,
                "done_reason": last_finish,
                "total_duration": elapsed_ns,
                "load_duration": 0,
                "prompt_eval_count": int(acc_usage.get("prompt_tokens") or 0),
                "eval_count": int(acc_usage.get("completion_tokens") or acc_timings.get("predicted_n") or 0),
                "eval_duration": elapsed_ns,
            }
            if is_chat:
                m_done: dict[str, Any] = {"role": "assistant", "content": ""}
                if tc_buf:
                    m_done["tool_calls"] = [
                        {
                            "function": {
                                "name": tc_buf[i]["name"],
                                "arguments": _safe_json_obj(tc_buf[i]["arguments"]),
                            }
                        }
                        for i in sorted(tc_buf)
                    ]
                done_obj["message"] = m_done
            else:
                done_obj["response"] = ""
            yield (json.dumps(done_obj, ensure_ascii=False) + "\n").encode("utf-8")
        finally:
            await upstream.aclose()
            await client.aclose()
            elapsed_s = time.perf_counter() - t0
            if acc_usage or acc_timings:
                try:
                    inp, ca, outp, gtps, ptps, ttft = _extract_usage_any(
                        {"usage": acc_usage, "timings": acc_timings},
                        elapsed_s,
                        first_ms or elapsed_s * 1000.0,
                    )
                    if inp + ca + outp > 0:
                        db.record_usage(
                            active_id, key_info["id"] if key_info else None, inp, ca, outp, gtps, ptps, ttft
                        )
                except Exception:
                    pass

    return StreamingResponse(ollama_ndjson_stream(), media_type="application/x-ndjson")


@app.post("/api/chat")
async def ollama_chat(request: Request):
    return await _proxy_ollama_llm(request, is_chat=True)


@app.post("/api/generate")
async def ollama_generate(request: Request):
    return await _proxy_ollama_llm(request, is_chat=False)


@app.post("/api/embed")
@app.post("/api/embeddings")
async def ollama_embed(request: Request):
    _authenticate_optional_local(request)
    active_id = await _require_running_llm_or_restore()
    body = await request.json()
    inp = body.get("input") if "input" in body else body.get("prompt", "")
    async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
        upstream = await client.post(
            f"{INTERNAL_BASE}/v1/embeddings",
            json={"model": active_id, "input": inp},
        )
    if upstream.status_code != 200:
        return JSONResponse(status_code=upstream.status_code, content={"error": upstream.text})
    data = upstream.json()
    vecs = [item.get("embedding", []) for item in (data.get("data") or [])]
    if request.scope.get("path") == "/api/embeddings":
        return {"embedding": vecs[0] if vecs else []}
    return {"model": body.get("model") or "local", "embeddings": vecs}


# ---------------- Static Web UI ----------------


@app.get("/")
def serve_index():
    return FileResponse(
        WEB_DIR / "index.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/{asset_path:path}")
def serve_asset(asset_path: str):
    target = (WEB_DIR / asset_path).resolve()
    if not target.is_relative_to(WEB_DIR.resolve()) or not target.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(
        target,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


def main() -> None:
    settings = db.get_settings()
    host = "0.0.0.0" if settings["allowLan"] else "127.0.0.1"
    print(f"LLM Station running at http://{host}:{GATEWAY_PORT}", flush=True)
    uvicorn.run(app, host=host, port=GATEWAY_PORT, log_level="warning")


if __name__ == "__main__":
    main()
