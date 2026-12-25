"""Universal multi-provider AI protocol translation layer for LLM Studio Gateway.

Supports:
- OpenAI Chat Completions / Completions / Embeddings / Models
- Azure OpenAI (/openai/deployments/{deployment}/...)
- Major Cloud OpenAI-Compatible Prefixes (DashScope/Qwen, Volcengine Ark, Zhipu GLM, OpenRouter, SiliconFlow)
- Anthropic Messages (/v1/messages, /v1/messages/count_tokens)
- OpenAI Responses (/v1/responses)
- Google Gemini API (/v1beta/models/*:generateContent, :streamGenerateContent, :countTokens)
- Ollama Native API (/api/version, /api/tags, /api/ps, /api/show, /api/chat, /api/generate, /api/embed)
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any

from server.version import APP_VERSION

_AZURE_DEPLOY_RE = re.compile(
    r"^/openai/deployments/[^/]+/(chat/completions|completions|embeddings)$"
)

_PROVIDER_PREFIXES = (
    "/compatible-mode/v1/",  # Alibaba DashScope / Qwen
    "/api/paas/v4/",         # Zhipu BigModel (GLM)
    "/api/v3/",              # Volcengine Ark (Doubao)
    "/api/v1/",              # OpenRouter / SiliconFlow / generic
    "/api/anthropic/v1/",    # Anthropic custom proxy prefix
    "/anthropic/v1/",        # Anthropic custom prefix
    "/openai/v1/",           # OpenAI custom prefix
)

_BARE_V1_PREFIXES = (
    "/messages",
    "/chat/completions",
    "/completions",
    "/responses",
    "/embeddings",
    "/images/generations",
    "/videos/generations",
    "/audio/speech",
    "/audio/transcriptions",
    "/models",
    "/event_logging/",
)


def normalize_provider_path(path: str) -> str:
    """Normalize provider-specific prefixes (Azure, DashScope, Zhipu, Volcengine, Anthropic, doubled /v1/v1)."""
    while "//" in path:
        path = path.replace("//", "/")

    m_az = _AZURE_DEPLOY_RE.match(path)
    if m_az:
        return "/v1/" + m_az.group(1)

    for pref in _PROVIDER_PREFIXES:
        if path.startswith(pref):
            path = "/v1/" + path[len(pref) :]
            break

    while path.startswith("/v1/v1/"):
        path = path[3:]

    if any(path == p or path.startswith(p + "/") for p in _BARE_V1_PREFIXES):
        path = "/v1" + path

    return path


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# ==================== Google Gemini API Adapter ====================


def _lower_json_schema(node: Any) -> Any:
    """Convert Gemini uppercase OpenAPI schema types (OBJECT/STRING/...) to JSON Schema lowercase."""
    if isinstance(node, list):
        return [_lower_json_schema(x) for x in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k == "type" and isinstance(v, str):
            out[k] = v.lower()
        else:
            out[k] = _lower_json_schema(v)
    return out


def gemini_models_list(ctx_size: int = 32768) -> dict[str, Any]:
    return {
        "models": [
            {
                "name": "models/local",
                "baseModelId": "local",
                "version": APP_VERSION,
                "displayName": "LLM Studio (local)",
                "description": "Local model served by LLM Studio",
                "inputTokenLimit": ctx_size,
                "outputTokenLimit": min(16384, ctx_size),
                "supportedGenerationMethods": [
                    "generateContent",
                    "streamGenerateContent",
                    "countTokens",
                    "embedContent",
                ],
            }
        ]
    }


def gemini_model_info(model_id: str, ctx_size: int = 32768) -> dict[str, Any]:
    clean = model_id.removeprefix("models/") or "local"
    return {
        "name": f"models/{clean}",
        "baseModelId": clean,
        "version": APP_VERSION,
        "displayName": f"LLM Studio ({clean})",
        "inputTokenLimit": ctx_size,
        "outputTokenLimit": min(16384, ctx_size),
        "supportedGenerationMethods": [
            "generateContent",
            "streamGenerateContent",
            "countTokens",
            "embedContent",
        ],
    }


def _gemini_parts_to_text(parts: Any) -> str:
    if isinstance(parts, str):
        return parts
    texts: list[str] = []
    for p in parts or []:
        if isinstance(p, str):
            texts.append(p)
        elif isinstance(p, dict) and isinstance(p.get("text"), str):
            if not p.get("thought"):
                texts.append(p["text"])
    return "".join(texts)


def gemini_request_to_openai(
    body: dict[str, Any],
    active_id: str,
    thinking_default: bool,
    stream: bool,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []

    sys_inst = body.get("systemInstruction") or body.get("system_instruction")
    if isinstance(sys_inst, dict):
        sys_txt = _gemini_parts_to_text(sys_inst.get("parts"))
        if sys_txt.strip():
            messages.append({"role": "system", "content": sys_txt})
    elif isinstance(sys_inst, str) and sys_inst.strip():
        messages.append({"role": "system", "content": sys_inst})

    call_seq = 0
    for item in body.get("contents") or []:
        if not isinstance(item, dict):
            continue
        raw_role = str(item.get("role") or "user").lower()
        parts = item.get("parts") or []

        if raw_role in ("model", "assistant"):
            text_chunks: list[str] = []
            tool_calls: list[dict[str, Any]] = []
            for p in parts:
                if not isinstance(p, dict):
                    continue
                if isinstance(p.get("text"), str) and not p.get("thought"):
                    text_chunks.append(p["text"])
                fc = p.get("functionCall") or p.get("function_call")
                if isinstance(fc, dict):
                    call_seq += 1
                    tool_calls.append(
                        {
                            "id": fc.get("id") or f"call_{call_seq}",
                            "type": "function",
                            "function": {
                                "name": str(fc.get("name") or ""),
                                "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                            },
                        }
                    )
            msg: dict[str, Any] = {"role": "assistant", "content": "".join(text_chunks) or (None if tool_calls else "")}
            if tool_calls:
                msg["tool_calls"] = tool_calls
            messages.append(msg)
        else:
            # User turn (may include text, inlineData images, or functionResponse tool results)
            user_parts: list[dict[str, Any]] = []
            tool_msgs: list[dict[str, Any]] = []
            for p in parts:
                if isinstance(p, str):
                    user_parts.append({"type": "text", "text": p})
                    continue
                if not isinstance(p, dict):
                    continue
                fr = p.get("functionResponse") or p.get("function_response")
                if isinstance(fr, dict):
                    resp_obj = fr.get("response")
                    content_str = (
                        resp_obj if isinstance(resp_obj, str) else json.dumps(resp_obj or {}, ensure_ascii=False)
                    )
                    tool_msgs.append(
                        {
                            "role": "tool",
                            "tool_call_id": fr.get("id") or f"call_{max(1, call_seq)}",
                            "name": str(fr.get("name") or ""),
                            "content": content_str,
                        }
                    )
                elif isinstance(p.get("text"), str):
                    user_parts.append({"type": "text", "text": p["text"]})
                elif isinstance(p.get("inlineData") or p.get("inline_data"), dict):
                    idata = p.get("inlineData") or p.get("inline_data")
                    mime = idata.get("mimeType") or idata.get("mime_type") or "image/png"
                    b64 = idata.get("data") or ""
                    if b64:
                        user_parts.append(
                            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
                        )
            messages.extend(tool_msgs)
            if user_parts:
                if all(up["type"] == "text" for up in user_parts):
                    messages.append({"role": "user", "content": "".join(up["text"] for up in user_parts)})
                else:
                    messages.append({"role": "user", "content": user_parts})

    if not messages:
        messages.append({"role": "user", "content": ""})

    oai: dict[str, Any] = {
        "model": active_id,
        "messages": messages,
        "stream": stream,
    }
    if stream:
        oai["stream_options"] = {"include_usage": True}

    # Tools translation
    oai_tools: list[dict[str, Any]] = []
    for tool_grp in body.get("tools") or []:
        if not isinstance(tool_grp, dict):
            continue
        decls = tool_grp.get("functionDeclarations") or tool_grp.get("function_declarations") or []
        for fn in decls:
            if not isinstance(fn, dict) or not fn.get("name"):
                continue
            params = fn.get("parameters") or fn.get("parametersJsonSchema") or {"type": "object", "properties": {}}
            oai_tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": fn["name"],
                        "description": fn.get("description") or "",
                        "parameters": _lower_json_schema(params),
                    },
                }
            )
    if oai_tools:
        oai["tools"] = oai_tools
        tcfg = body.get("toolConfig") or body.get("tool_config") or {}
        fcc = tcfg.get("functionCallingConfig") or tcfg.get("function_calling_config") or {}
        mode = str(fcc.get("mode") or "").upper()
        if mode == "NONE":
            oai["tool_choice"] = "none"
        elif mode == "ANY":
            oai["tool_choice"] = "required"
        elif mode == "AUTO":
            oai["tool_choice"] = "auto"

    # Generation config & thinking config
    gcfg = body.get("generationConfig") or body.get("generation_config") or {}
    if isinstance(gcfg, dict):
        if gcfg.get("temperature") is not None:
            oai["temperature"] = gcfg["temperature"]
        if gcfg.get("topP") is not None:
            oai["top_p"] = gcfg["topP"]
        elif gcfg.get("top_p") is not None:
            oai["top_p"] = gcfg["top_p"]
        max_tok = gcfg.get("maxOutputTokens") or gcfg.get("max_output_tokens")
        if max_tok is not None:
            oai["max_tokens"] = int(max_tok)
        stops = gcfg.get("stopSequences") or gcfg.get("stop_sequences")
        if stops:
            oai["stop"] = stops
        if gcfg.get("responseMimeType") == "application/json" or gcfg.get("response_mime_type") == "application/json":
            oai["response_format"] = {"type": "json_object"}

        think_on = thinking_default
        tconf = gcfg.get("thinkingConfig") or gcfg.get("thinking_config")
        if isinstance(tconf, dict):
            budget = tconf.get("thinkingBudget") if "thinkingBudget" in tconf else tconf.get("thinking_budget")
            if budget is not None:
                think_on = int(budget) != 0
            elif "includeThoughts" in tconf or "include_thoughts" in tconf:
                think_on = bool(tconf.get("includeThoughts", tconf.get("include_thoughts")))
        oai["chat_template_kwargs"] = {"enable_thinking": think_on}
    else:
        oai["chat_template_kwargs"] = {"enable_thinking": thinking_default}

    return oai


def _map_finish_reason_to_gemini(reason: str | None) -> str | None:
    if not reason:
        return None
    r = reason.lower()
    if r == "length":
        return "MAX_TOKENS"
    if r in ("stop", "tool_calls", "function_call"):
        return "STOP"
    if r == "content_filter":
        return "SAFETY"
    return "STOP"


def _usage_to_gemini(usage: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(usage, dict) or not usage:
        return None
    prompt_tok = int(usage.get("prompt_tokens") or 0)
    comp_tok = int(usage.get("completion_tokens") or 0)
    total_tok = int(usage.get("total_tokens") or (prompt_tok + comp_tok))
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0)
    out = {
        "promptTokenCount": prompt_tok,
        "candidatesTokenCount": comp_tok,
        "totalTokenCount": total_tok,
    }
    if cached > 0:
        out["cachedContentTokenCount"] = cached
    return out


def openai_response_to_gemini(data: dict[str, Any], req_model: str = "local") -> dict[str, Any]:
    choices = data.get("choices") or []
    candidates: list[dict[str, Any]] = []
    for idx, ch in enumerate(choices):
        msg = ch.get("message") or {}
        parts: list[dict[str, Any]] = []
        reasoning = msg.get("reasoning_content") or msg.get("reasoning")
        if isinstance(reasoning, str) and reasoning:
            parts.append({"text": reasoning, "thought": True})
        content = msg.get("content")
        if isinstance(content, str) and content:
            parts.append({"text": content})
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except Exception:
                parsed_args = {"raw": str(raw_args)}
            parts.append(
                {
                    "functionCall": {
                        "id": tc.get("id") or f"call_{idx}",
                        "name": fn.get("name") or "",
                        "args": parsed_args if isinstance(parsed_args, dict) else {},
                    }
                }
            )
        if not parts:
            parts.append({"text": ""})
        cand: dict[str, Any] = {
            "index": idx,
            "content": {"role": "model", "parts": parts},
        }
        fr = _map_finish_reason_to_gemini(ch.get("finish_reason"))
        if fr:
            cand["finishReason"] = fr
        candidates.append(cand)

    out: dict[str, Any] = {
        "candidates": candidates,
        "modelVersion": req_model or "local",
    }
    um = _usage_to_gemini(data.get("usage"))
    if um:
        out["usageMetadata"] = um
    return out


def openai_chunk_to_gemini(
    chunk: dict[str, Any],
    req_model: str,
    tc_buf: dict[int, dict[str, str]],
) -> dict[str, Any] | None:
    choices = chunk.get("choices") or []
    um = _usage_to_gemini(chunk.get("usage"))
    parts: list[dict[str, Any]] = []
    finish_reason: str | None = None

    if choices:
        ch = choices[0]
        delta = ch.get("delta") or {}
        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
        if isinstance(reasoning, str) and reasoning:
            parts.append({"text": reasoning, "thought": True})
        content = delta.get("content")
        if isinstance(content, str) and content:
            parts.append({"text": content})

        # Accumulate OpenAI streamed tool_calls chunks until finish_reason arrives
        for tc in delta.get("tool_calls") or []:
            tidx = int(tc.get("index") or 0)
            entry = tc_buf.setdefault(tidx, {"id": "", "name": "", "arguments": ""})
            if tc.get("id"):
                entry["id"] = str(tc["id"])
            fn = tc.get("function") or {}
            if fn.get("name"):
                entry["name"] += str(fn["name"])
            if fn.get("arguments"):
                entry["arguments"] += str(fn["arguments"])

        raw_fr = ch.get("finish_reason")
        if raw_fr:
            finish_reason = _map_finish_reason_to_gemini(raw_fr)
            if tc_buf:
                for tidx in sorted(tc_buf):
                    entry = tc_buf[tidx]
                    try:
                        parsed_args = json.loads(entry["arguments"] or "{}")
                    except Exception:
                        parsed_args = {}
                    parts.append(
                        {
                            "functionCall": {
                                "id": entry["id"] or f"call_{tidx + 1}",
                                "name": entry["name"],
                                "args": parsed_args if isinstance(parsed_args, dict) else {},
                            }
                        }
                    )
                tc_buf.clear()

    if not parts and not finish_reason and not um:
        return None

    out: dict[str, Any] = {"modelVersion": req_model or "local"}
    if parts or finish_reason:
        cand: dict[str, Any] = {
            "index": 0,
            "content": {"role": "model", "parts": parts or [{"text": ""}]},
        }
        if finish_reason:
            cand["finishReason"] = finish_reason
        out["candidates"] = [cand]
    if um:
        out["usageMetadata"] = um
    return out


# ==================== Ollama Native API Adapter ====================


def ollama_tags_payload(llm_models: list[dict[str, Any]]) -> dict[str, Any]:
    now_iso = _iso_now()
    models: list[dict[str, Any]] = [
        {
            "name": "local:latest",
            "model": "local",
            "modified_at": now_iso,
            "size": 0,
            "digest": "llm-studio-local",
            "details": {
                "parent_model": "",
                "format": "gguf",
                "family": "llm-studio",
                "families": ["llm-studio"],
                "parameter_size": "local",
                "quantization_level": "GGUF",
            },
        }
    ]
    for m in llm_models:
        sz_bytes = int(float(m.get("sizeGb") or 0) * (1024**3))
        models.append(
            {
                "name": m["name"],
                "model": m["id"],
                "modified_at": now_iso,
                "size": sz_bytes,
                "digest": f"llm-studio-{m['id']}",
                "details": {
                    "parent_model": "",
                    "format": "gguf",
                    "family": "llm",
                    "families": ["llm"],
                    "parameter_size": f"{m.get('sizeGb', 0)}GB",
                    "quantization_level": m.get("formatTag") or "GGUF",
                },
            }
        )
    return {"models": models}


def ollama_ps_payload(running_model: dict[str, Any] | None, ctx_size: int) -> dict[str, Any]:
    if not running_model:
        return {"models": []}
    vram_bytes = int(float(running_model.get("vramGb") or 0) * (1024**3))
    sz_bytes = int(float(running_model.get("sizeGb") or 0) * (1024**3))
    return {
        "models": [
            {
                "name": running_model["name"],
                "model": "local",
                "size": sz_bytes,
                "digest": f"llm-studio-{running_model['id']}",
                "details": {
                    "format": "gguf",
                    "family": "llm",
                    "quantization_level": "GGUF",
                },
                "expires_at": "2099-12-31T23:59:59Z",
                "size_vram": vram_bytes,
                "context_length": ctx_size,
            }
        ]
    }


def ollama_show_payload(model_name: str, ctx_size: int) -> dict[str, Any]:
    return {
        "modelfile": f"FROM {model_name or 'local'}",
        "parameters": f"num_ctx {ctx_size}",
        "template": "{{ .Prompt }}",
        "details": {
            "parent_model": "",
            "format": "gguf",
            "family": "llm",
            "families": ["llm"],
            "parameter_size": "local",
            "quantization_level": "GGUF",
        },
        "model_info": {
            "general.architecture": "llama",
            "llama.context_length": ctx_size,
        },
        "capabilities": ["completion", "tools", "thinking"],
    }


def _apply_ollama_options(oai: dict[str, Any], body: dict[str, Any], thinking_default: bool) -> None:
    opts = body.get("options") or {}
    if isinstance(opts, dict):
        if opts.get("temperature") is not None:
            oai["temperature"] = opts["temperature"]
        if opts.get("top_p") is not None:
            oai["top_p"] = opts["top_p"]
        if opts.get("num_predict") is not None and int(opts["num_predict"]) > 0:
            oai["max_tokens"] = int(opts["num_predict"])
        if opts.get("stop"):
            oai["stop"] = opts["stop"]
        if opts.get("seed") is not None:
            oai["seed"] = int(opts["seed"])
        if opts.get("repeat_penalty") is not None:
            oai["repeat_penalty"] = opts["repeat_penalty"]

    fmt = body.get("format")
    if fmt == "json":
        oai["response_format"] = {"type": "json_object"}
    elif isinstance(fmt, dict):
        oai["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "ollama_schema", "schema": fmt},
        }

    think = body.get("think")
    think_on = thinking_default if think is None else bool(think)
    oai["chat_template_kwargs"] = {"enable_thinking": think_on}


def ollama_chat_to_openai(
    body: dict[str, Any],
    active_id: str,
    thinking_default: bool,
) -> dict[str, Any]:
    msgs: list[dict[str, Any]] = []
    for m in body.get("messages") or []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user")
        content = m.get("content") or ""
        images = m.get("images") or []
        if images and role == "user":
            parts: list[dict[str, Any]] = []
            if content:
                parts.append({"type": "text", "text": str(content)})
            for img_b64 in images:
                if isinstance(img_b64, str) and img_b64:
                    url = img_b64 if img_b64.startswith("data:") else f"data:image/png;base64,{img_b64}"
                    parts.append({"type": "image_url", "image_url": {"url": url}})
            entry: dict[str, Any] = {"role": role, "content": parts}
        else:
            entry = {"role": role, "content": content}
        if m.get("tool_calls"):
            norm_tcs = []
            for idx, tc in enumerate(m["tool_calls"]):
                fn = tc.get("function") or {}
                args = fn.get("arguments")
                arg_str = args if isinstance(args, str) else json.dumps(args or {}, ensure_ascii=False)
                norm_tcs.append(
                    {
                        "id": tc.get("id") or f"call_{idx + 1}",
                        "type": "function",
                        "function": {"name": fn.get("name") or "", "arguments": arg_str},
                    }
                )
            entry["tool_calls"] = norm_tcs
        if role == "tool" and m.get("tool_name"):
            entry["name"] = m["tool_name"]
        msgs.append(entry)

    is_stream = body.get("stream", True) is not False
    oai: dict[str, Any] = {
        "model": active_id,
        "messages": msgs or [{"role": "user", "content": ""}],
        "stream": is_stream,
    }
    if is_stream:
        oai["stream_options"] = {"include_usage": True}
    if body.get("tools"):
        oai["tools"] = body["tools"]
    _apply_ollama_options(oai, body, thinking_default)
    return oai


def ollama_generate_to_openai(
    body: dict[str, Any],
    active_id: str,
    thinking_default: bool,
) -> dict[str, Any]:
    msgs: list[dict[str, Any]] = []
    if body.get("system"):
        msgs.append({"role": "system", "content": str(body["system"])})
    prompt = str(body.get("prompt") or "")
    images = body.get("images") or []
    if images:
        parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for img_b64 in images:
            if isinstance(img_b64, str) and img_b64:
                url = img_b64 if img_b64.startswith("data:") else f"data:image/png;base64,{img_b64}"
                parts.append({"type": "image_url", "image_url": {"url": url}})
        msgs.append({"role": "user", "content": parts})
    else:
        msgs.append({"role": "user", "content": prompt})

    is_stream = body.get("stream", True) is not False
    oai: dict[str, Any] = {
        "model": active_id,
        "messages": msgs,
        "stream": is_stream,
    }
    if is_stream:
        oai["stream_options"] = {"include_usage": True}
    _apply_ollama_options(oai, body, thinking_default)
    return oai


def openai_response_to_ollama(
    data: dict[str, Any],
    req_model: str,
    is_chat: bool,
    elapsed_ns: int,
) -> dict[str, Any]:
    ch = (data.get("choices") or [{}])[0]
    msg = ch.get("message") or {}
    text = msg.get("content") or ""
    thinking = msg.get("reasoning_content") or msg.get("reasoning") or ""
    usage = data.get("usage") or {}
    prompt_tok = int(usage.get("prompt_tokens") or 0)
    eval_tok = int(usage.get("completion_tokens") or 0)

    out: dict[str, Any] = {
        "model": req_model or "local",
        "created_at": _iso_now(),
        "done": True,
        "done_reason": ch.get("finish_reason") or "stop",
        "total_duration": elapsed_ns,
        "load_duration": 0,
        "prompt_eval_count": prompt_tok,
        "prompt_eval_duration": 0,
        "eval_count": eval_tok,
        "eval_duration": max(1, elapsed_ns),
    }
    if is_chat:
        m_out: dict[str, Any] = {"role": "assistant", "content": text}
        if thinking:
            m_out["thinking"] = thinking
        if msg.get("tool_calls"):
            m_out["tool_calls"] = [
                {
                    "function": {
                        "name": (tc.get("function") or {}).get("name") or "",
                        "arguments": _safe_json_obj((tc.get("function") or {}).get("arguments")),
                    }
                }
                for tc in msg["tool_calls"]
            ]
        out["message"] = m_out
    else:
        out["response"] = text
        if thinking:
            out["thinking"] = thinking
    return out


def _safe_json_obj(val: Any) -> dict[str, Any]:
    if isinstance(val, dict):
        return val
    if isinstance(val, str):
        try:
            p = json.loads(val)
            return p if isinstance(p, dict) else {"raw": val}
        except Exception:
            return {"raw": val}
    return {}


def openai_chunk_to_ollama(
    chunk: dict[str, Any],
    req_model: str,
    is_chat: bool,
    t0_ns: int,
    tc_buf: dict[int, dict[str, str]],
) -> dict[str, Any] | None:
    choices = chunk.get("choices") or []
    usage = chunk.get("usage") or {}
    now_iso = _iso_now()

    if choices:
        ch = choices[0]
        delta = ch.get("delta") or {}
        content = delta.get("content") or ""
        thinking = delta.get("reasoning_content") or delta.get("reasoning") or ""
        finish_reason = ch.get("finish_reason")

        for tc in delta.get("tool_calls") or []:
            tidx = int(tc.get("index") or 0)
            entry = tc_buf.setdefault(tidx, {"name": "", "arguments": ""})
            fn = tc.get("function") or {}
            if fn.get("name"):
                entry["name"] += str(fn["name"])
            if fn.get("arguments"):
                entry["arguments"] += str(fn["arguments"])

        if content or thinking:
            if is_chat:
                m_out: dict[str, Any] = {"role": "assistant", "content": content}
                if thinking:
                    m_out["thinking"] = thinking
                return {"model": req_model or "local", "created_at": now_iso, "message": m_out, "done": False}
            item: dict[str, Any] = {"model": req_model or "local", "created_at": now_iso, "response": content, "done": False}
            if thinking:
                item["thinking"] = thinking
            return item

        if finish_reason:
            elapsed_ns = max(1, time.perf_counter_ns() - t0_ns)
            done_obj: dict[str, Any] = {
                "model": req_model or "local",
                "created_at": now_iso,
                "done": True,
                "done_reason": finish_reason,
                "total_duration": elapsed_ns,
                "prompt_eval_count": int(usage.get("prompt_tokens") or 0),
                "eval_count": int(usage.get("completion_tokens") or 0),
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
                    tc_buf.clear()
                done_obj["message"] = m_done
            else:
                done_obj["response"] = ""
            return done_obj

    return None
