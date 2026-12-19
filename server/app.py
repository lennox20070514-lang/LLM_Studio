"""LLM Station — Unified FastAPI backend (Web UI + Admin API + OpenAI Gateway)."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from server.db import DEFAULT_DOWNLOAD_DIR, PROJECT_ROOT, StationDB
from server.downloader import MIRRORS, MODEL_CATALOG, DownloadManager
from server.hardware import get_gpu_live, get_hardware_snapshot
from server.runtime import INTERNAL_BASE, LlamaRuntime, discover_gguf_models

WEB_DIR = PROJECT_ROOT / "web"
GATEWAY_PORT = 8787

db = StationDB()
runtime = LlamaRuntime()
downloads = DownloadManager()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    runtime.stop()


app = FastAPI(title="LLM Station", lifespan=lifespan)


def _build_snapshot() -> dict[str, Any]:
    settings = db.get_settings()
    hw = get_hardware_snapshot()
    discovered = discover_gguf_models(settings["downloadDir"])
    stats_map = db.get_all_model_stats()
    running_ids = runtime.get_running_ids()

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
                "estTps": m["estTps"],
                "measuredTps": st.get("measuredTps"),
                "tokens": st.get("tokens", 0),
                "cacheHit": st.get("cacheHit", 0.0),
            }
        )

    lan_ip = hw.get("lanIp") or "127.0.0.1"
    return {
        "hardware": hw,
        "vramUsedGb": hw["vramUsedGb"],
        "gateway": {
            "baseUrl": f"http://127.0.0.1:{GATEWAY_PORT}/v1",
            "lanBaseUrl": f"http://{lan_ip}:{GATEWAY_PORT}/v1",
            "modelAlias": "local",
            "allowLan": settings["allowLan"],
        },
        "smartModality": settings["smartModality"],
        "activeMirror": settings["activeMirror"],
        "downloadDir": settings["downloadDir"],
        "defaultDownloadDir": DEFAULT_DOWNLOAD_DIR,
        "mirrors": MIRRORS,
        "catalog": MODEL_CATALOG,
        "downloads": downloads.get_active(),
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
    gpu = get_gpu_live()
    return {
        "vramUsedGb": gpu["vramUsedGb"],
        "vramTotalGb": gpu["vramTotalGb"],
        "runningModelIds": runtime.get_running_ids(),
        "downloads": downloads.get_active(),
    }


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
    ctx = target["defaultCtx"]
    db.set_setting("ctx_size", str(ctx))

    try:
        await asyncio.to_thread(runtime.start, target, ctx)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {"swapped": swapped, "snapshot": _build_snapshot()}


@app.post("/api/models/stop")
async def api_stop_model():
    await asyncio.to_thread(runtime.stop)
    return {"snapshot": _build_snapshot()}


class ContextReq(BaseModel):
    ctxSize: int


@app.post("/api/models/context")
async def api_update_context(req: ContextReq):
    if req.ctxSize not in (4096, 8192, 16384, 32768, 65536, 131072):
        raise HTTPException(status_code=400, detail="不支持的上下文长度")
    db.set_setting("ctx_size", str(req.ctxSize))

    if runtime.is_alive() and runtime.active_model_id:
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
    customRepo: str | None = None


@app.post("/api/models/download")
def api_download_model(req: DownloadReq):
    if req.category != "llm":
        raise HTTPException(
            status_code=400, detail="多模态推理引擎将在 Phase 2 接入，当前支持语言模型下载"
        )
    settings = db.get_settings()
    dest_dir = Path(settings["downloadDir"])
    mirror_id = settings["activeMirror"]

    if req.catalogId:
        item = next((x for x in MODEL_CATALOG["llm"] if x["id"] == req.catalogId), None)
        if not item:
            raise HTTPException(status_code=404, detail="未找到该预设模型")
        task = downloads.start_gguf_download(
            item["id"], mirror_id, item["repo"], item["file"], dest_dir
        )
        return {"task": task, "snapshot": _build_snapshot()}

    raise HTTPException(status_code=400, detail="请从目录选择模型或指定具体 GGUF 文件")


class CreateKeyReq(BaseModel):
    name: str = ""


@app.post("/api/keys")
def api_create_key(req: CreateKeyReq):
    item = db.create_key(req.name)
    return {"key": item, "snapshot": _build_snapshot()}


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
    activeMirror: str | None = None
    downloadDir: str | None = None


@app.post("/api/settings")
def api_update_settings(patch: SettingsPatch):
    if patch.smartModality is not None:
        db.set_setting("smart_modality", "1" if patch.smartModality else "0")
    if patch.allowLan is not None:
        db.set_setting("allow_lan", "1" if patch.allowLan else "0")
    if patch.activeMirror is not None:
        db.set_setting("active_mirror", patch.activeMirror)
    if patch.downloadDir is not None:
        clean = patch.downloadDir.strip() or DEFAULT_DOWNLOAD_DIR
        db.set_setting("download_dir", clean)
    return {"snapshot": _build_snapshot()}


# ---------------- OpenAI-Compatible Gateway (/v1/*) ----------------


def _authenticate_v1(request: Request) -> dict[str, Any]:
    auth = request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail={"error": {"message": "Missing Bearer API key", "type": "auth_error"}},
        )
    token = auth[7:].strip()
    key_info = db.validate_key(token)
    if not key_info:
        raise HTTPException(
            status_code=401,
            detail={"error": {"message": "Invalid or paused API key", "type": "auth_error"}},
        )
    return key_info


@app.get("/v1/models")
def v1_models(request: Request):
    _authenticate_v1(request)
    now = int(time.time())
    data = [{"id": "local", "object": "model", "created": now, "owned_by": "llm-station"}]
    if runtime.is_alive() and runtime.active_model_id:
        data.append(
            {
                "id": runtime.active_model_id,
                "object": "model",
                "created": now,
                "owned_by": "llm-station",
            }
        )
    return {"object": "list", "data": data}


def _extract_usage_and_timings(
    obj: dict[str, Any], elapsed_s: float, ttft_ms: float
) -> tuple[int, int, int, float, float, float]:
    usage = obj.get("usage") or {}
    timings = obj.get("timings") or {}

    prompt_total = int(usage.get("prompt_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    cache_tokens = int(details.get("cached_tokens") or timings.get("cache_n") or 0)
    input_tokens = max(0, prompt_total - cache_tokens)
    output_tokens = int(usage.get("completion_tokens") or timings.get("predicted_n") or 0)

    gen_tps = float(timings.get("predicted_per_second") or 0.0)
    prefill_tps = float(timings.get("prompt_per_second") or 0.0)
    prompt_ms = float(timings.get("prompt_ms") or ttft_ms)

    if gen_tps <= 0 and output_tokens > 0 and elapsed_s > 0:
        gen_tps = output_tokens / elapsed_s
    return input_tokens, cache_tokens, output_tokens, gen_tps, prefill_tps, prompt_ms


@app.post("/v1/chat/completions")
async def v1_chat_completions(request: Request):
    key_info = _authenticate_v1(request)

    if not runtime.is_alive() or not runtime.active_model_id:
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "message": "当前没有运行中的本地语言模型，请在 LLM Station 中启用一个模型。",
                    "type": "service_unavailable",
                }
            },
        )

    body = await request.json()
    active_id = runtime.active_model_id
    settings = db.get_settings()

    # Single-active tolerant routing: always forward to active model
    body["model"] = active_id

    # 0-second hot thinking toggle via chat_template_kwargs (respects explicit caller override)
    ctk = body.get("chat_template_kwargs")
    if not isinstance(ctk, dict):
        ctk = {}
    if "enable_thinking" not in ctk:
        ctk["enable_thinking"] = settings["thinking"]
    body["chat_template_kwargs"] = ctk

    is_stream = bool(body.get("stream", False))
    if is_stream:
        so = body.get("stream_options")
        if not isinstance(so, dict):
            so = {}
        so.setdefault("include_usage", True)
        body["stream_options"] = so

    t0 = time.perf_counter()

    if not is_stream:
        async with httpx.AsyncClient(timeout=300.0) as client:
            upstream = await client.post(
                f"{INTERNAL_BASE}/v1/chat/completions", json=body
            )
        elapsed_s = time.perf_counter() - t0
        if upstream.status_code == 200:
            try:
                data = upstream.json()
                inp, ca, outp, gtps, ptps, ttft = _extract_usage_and_timings(
                    data, elapsed_s, elapsed_s * 1000.0
                )
                db.record_usage(active_id, key_info["id"], inp, ca, outp, gtps, ptps, ttft)
            except Exception:
                pass
        return JSONResponse(status_code=upstream.status_code, content=upstream.json())

    # Streaming SSE transparent pass-through + real usage/speed capture
    async def event_stream():
        first_token_ms: float | None = None
        last_stats_obj: dict[str, Any] = {}
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST", f"{INTERNAL_BASE}/v1/chat/completions", json=body
            ) as upstream:
                async for line in upstream.aiter_lines():
                    if first_token_ms is None and line.startswith("data: ") and line != "data: [DONE]":
                        first_token_ms = (time.perf_counter() - t0) * 1000.0
                    if line.startswith("data: ") and line != "data: [DONE]":
                        try:
                            parsed = json.loads(line[6:])
                            if "usage" in parsed or "timings" in parsed:
                                last_stats_obj.update(parsed)
                        except Exception:
                            pass
                    yield (line + "\n").encode("utf-8")

        elapsed_s = time.perf_counter() - t0
        if last_stats_obj:
            try:
                inp, ca, outp, gtps, ptps, ttft = _extract_usage_and_timings(
                    last_stats_obj, elapsed_s, first_token_ms or elapsed_s * 1000.0
                )
                db.record_usage(active_id, key_info["id"], inp, ca, outp, gtps, ptps, ttft)
            except Exception:
                pass

    return StreamingResponse(event_stream(), media_type="text/event-stream")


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
