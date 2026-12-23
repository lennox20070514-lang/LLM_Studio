"""LLM Station — Unified FastAPI backend (Web UI + Admin API + Multi-Protocol AI Gateway).

Supports OpenAI Chat Completions (/v1/chat/completions), Anthropic Messages (/v1/messages,
/v1/messages/count_tokens for Claude Code / CC Switch), and OpenAI Responses (/v1/responses
for Codex / CC Switch). Automatically normalizes doubled /v1/v1/* paths.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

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
from server.hardware import get_gpu_live, get_hardware_snapshot
from server.paths import DATA_DIR, GATEWAY_LOG, WEB_DIR
from server.runtime import INTERNAL_BASE, LlamaRuntime, discover_gguf_models
from server.runtime_installer import RuntimeInstaller
from server.updater import AppUpdater
from server.version import APP_NAME, APP_VERSION, GITHUB_URL

GATEWAY_PORT = 8787

db = StationDB()
runtime = LlamaRuntime()
downloads = DownloadManager()
runtime_installer = RuntimeInstaller()
updater = AppUpdater()

_window_activator: Callable[[], bool] | None = None


def register_window_activator(cb: Callable[[], bool]) -> None:
    global _window_activator
    _window_activator = cb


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
    probe_mirrors_async()
    updater.check_async()
    yield
    runtime.stop()


app = FastAPI(title=APP_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def normalize_and_log(request: Request, call_next):
    # Collapse repeated slashes & normalize doubled /v1/v1/... or omitted /v1 prefixes
    path = request.scope.get("path", "")
    while "//" in path:
        path = path.replace("//", "/")
    while path.startswith("/v1/v1/"):
        path = path[3:]
    bare_v1_prefixes = (
        "/messages",
        "/chat/completions",
        "/completions",
        "/responses",
        "/embeddings",
        "/models",
        "/event_logging/",
        "/api/hello",
    )
    if any(path == p or path.startswith(p + "/") for p in bare_v1_prefixes):
        if not path.startswith("/api/"):
            path = "/v1" + path
    request.scope["path"] = path

    t0 = time.perf_counter()
    resp = await call_next(request)
    final_path = request.scope.get("path", "")
    if final_path.startswith("/v1/"):
        _log_gateway(request.method, final_path, resp.status_code, (time.perf_counter() - t0) * 1000.0)
    return resp


def _collect_unified_downloads(rt_status: dict[str, Any], upd_status: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    # Runtime install task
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
    # GGUF model downloads
    for task in downloads.get_active().values():
        items.append(task)
    return items


def _build_snapshot() -> dict[str, Any]:
    settings = db.get_settings()
    hw = get_hardware_snapshot()
    discovered = discover_gguf_models(settings["downloadDir"])
    stats_map = db.get_all_model_stats()
    running_ids = runtime.get_running_ids()
    rt_status = runtime_installer.get_status(hw["gpu"], hw["driver"])
    upd_status = updater.get_status()

    models = []
    benchmarks: dict[str, Any] = {}
    for m in discovered:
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
            }
        )

    lan_ip = hw.get("lanIp") or "127.0.0.1"
    return {
        "app": {
            "name": APP_NAME,
            "version": APP_VERSION,
            "githubUrl": GITHUB_URL,
        },
        "hardware": hw,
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
        "downloads": downloads.get_active(),
        "downloadQueue": _collect_unified_downloads(rt_status, upd_status),
        "runtime": rt_status,
        "update": upd_status,
        "runningModelIds": running_ids,
        "activeConfig": {
            "ctxSize": runtime.active_ctx_size if running_ids else settings["ctxSize"],
            "thinking": settings["thinking"],
        },
        "benchmarks": benchmarks,
        "models": models,
        "keys": db.list_keys(),
        "dailySeries": db.get_daily_series(364),
    }


# ---------------- Admin API ----------------


@app.get("/api/snapshot")
def api_snapshot():
    return _build_snapshot()


@app.get("/api/telemetry")
def api_telemetry():
    hw = get_hardware_snapshot()
    rt_status = runtime_installer.get_status(hw["gpu"], hw["driver"])
    upd_status = updater.get_status()
    return {
        "vramUsedGb": hw["vramUsedGb"],
        "vramTotalGb": hw["vramTotalGb"],
        "runningModelIds": runtime.get_running_ids(),
        "downloads": downloads.get_active(),
        "downloadQueue": _collect_unified_downloads(rt_status, upd_status),
        "runtime": rt_status,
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
    target: str = "models"  # models | logs | custom
    path: str | None = None


@app.post("/api/system/open-dir")
def api_open_dir(req: OpenDirReq):
    settings = db.get_settings()
    if req.target == "logs":
        p = DATA_DIR / "logs"
    elif req.target == "custom" and req.path:
        p = Path(req.path)
    else:
        base = Path(settings["downloadDir"])
        gguf = base / "gguf"
        p = gguf if gguf.exists() else base
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(p))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法打开目录: {exc}") from exc
    return {"opened": str(p)}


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
        "gateway": gw_tail,
    }


@app.post("/api/downloads/clear")
def api_clear_downloads():
    downloads.clear_finished()
    runtime_installer.clear_finished()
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
        st = updater.start_update(prefer_domestic=prefer_domestic, stop_runtime_cb=runtime.stop)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"update": st, "snapshot": _build_snapshot()}


@app.delete("/api/models/{model_id}")
async def api_delete_model(model_id: str):
    settings = db.get_settings()
    discovered = discover_gguf_models(settings["downloadDir"])
    target = next((m for m in discovered if m["id"] == model_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="模型不存在")
    if runtime.is_alive() and runtime.active_model_id == model_id:
        await asyncio.to_thread(runtime.stop)
    p = Path(target["path"])
    try:
        if p.exists():
            p.unlink()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"删除模型文件失败: {exc}") from exc
    return {"snapshot": _build_snapshot()}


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


class StartModelReq(BaseModel):
    modelId: str


@app.post("/api/models/start")
async def api_start_model(req: StartModelReq):
    settings = db.get_settings()
    discovered = discover_gguf_models(settings["downloadDir"])
    target = next((m for m in discovered if m["id"] == req.modelId), None)
    if not target:
        raise HTTPException(status_code=404, detail="模型不存在")

    prev_name = runtime.active_model_name if runtime.is_alive() else None
    swapped = [prev_name] if prev_name and prev_name != target["name"] else []
    saved_ctx = db.get_model_ctx(target["id"])
    ctx = saved_ctx or target["defaultCtx"]
    db.set_setting("ctx_size", str(ctx))

    try:
        await asyncio.to_thread(runtime.start, target, ctx)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {"swapped": swapped, "ctxSize": ctx, "snapshot": _build_snapshot()}


@app.post("/api/models/stop")
async def api_stop_model():
    await asyncio.to_thread(runtime.stop)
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
        discovered = discover_gguf_models(settings["downloadDir"])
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


class QuickChatReq(BaseModel):
    messages: list[dict[str, Any]]
    thinking: bool | None = None


@app.post("/api/chat/stream")
async def api_quick_chat_stream(req: QuickChatReq):
    active_id = _require_running_llm()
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


@app.post("/api/models/download")
def api_download_model(req: DownloadReq):
    if req.category != "llm":
        raise HTTPException(
            status_code=400, detail="多模态推理引擎将在 Phase 2 接入，当前支持语言模型下载"
        )
    settings = db.get_settings()
    dest_dir = Path(settings["downloadDir"])
    mirror_id = settings["activeMirror"]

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

        ctk = body.get("chat_template_kwargs")
        if not isinstance(ctk, dict):
            ctk = {}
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
    active_id = _require_running_llm()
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
    active_id = _require_running_llm()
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
    active_id = _require_running_llm()
    body = await request.json()
    body["model"] = active_id
    async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
        upstream = await client.post(f"{INTERNAL_BASE}/v1/embeddings", json=body)
    return JSONResponse(status_code=upstream.status_code, content=upstream.json())


@app.api_route("/api/hello", methods=["GET", "HEAD"])
@app.api_route("/v1/api/hello", methods=["GET", "HEAD"])
async def claude_code_hello():
    return {"ok": True}


@app.post("/api/event_logging/batch")
@app.post("/v1/event_logging/batch")
async def claude_code_telemetry_noop():
    return {"ok": True}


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
    if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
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
