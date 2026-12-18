# 技术架构草案（路线 B）

> 对应需求文档：[REQUIREMENTS.md](./REQUIREMENTS.md)  
> 阶段状态：Phase 1 架构定型中（当前优先完成目录自包含规范、运行时与模型下载；开发阶段先不急于打包 `.exe`，支持 Mock 网关调 UI 与 `uv` 管环境，待用户指示后启动编码）

---

## 1. 路线 B 技术栈对比与建议

目标是做出接近 **PCL 体验** 的轻量原生本地应用（极小体积、免装系统 Python、双击即用、带托盘/CLI），推荐在以下两种原生方案中二选一：

| 方案 | 后端 / 核心 | 界面载体 | 优势 | 权衡 |
| :--- | :--- | :--- | :--- | :--- |
| **B1（推荐优先）** | **Go**（单二进制 + `embed` 前端 + 纯 Go SQLite） | 内嵌 Web UI（支持浏览器打开或薄 WebView2 桌面壳，如 Wails） | 写 HTTP/SSE 反向代理、并发分片下载、子进程管理极其顺手；编译极快；单 exe 无外部依赖；天然同时提供 `llm` CLI 与本地后台服务 | 需要安装 Go 工具链（`winget install GoLang.Go`） |
| **B2** | **Tauri 2 (Rust)** | 原生 WebView2 + 轻量前端（Vite/React 或 Solid） | 安装包极小（<10 MB），原生桌面手感极好 | Rust 写流式代理与异步调度开发迭代略慢于 Go，需装 Rust + MSVC Build Tools |

> **阶段化工程策略（v0.2 更新）**：
> 1. **自包含目录结构**：运行时、模型权重、虚拟环境、配置与 SQLite 全部统一收口在项目目录 `data/` 内，由 App 统一管理。
> 2. **先跑通 & Mock 调 UI，不急着打 `.exe`**：
>    - UI 界面可先接入一个轻量的 **Mock Gateway（模拟网关）**，返回模拟的显存状态、模型切换、Key 生成、Token 统计与 `tok/s` 曲线，便于低成本快速打磨视觉与交互。
>    - 底层环境与后续多模态依赖支持通过 **`uv`** 统一隔离与管理；核心服务先保证跑稳跑顺，最终分发阶段再考虑原生单文件 / 桌面壳（如 Go+Wails 或 Tauri）打包。
> 3. **Key 与 Base URL 规范待专项讨论**：在接入真实网关前单独对齐 Key 规则、端口路径、模型别名与 Harness 适配细节。

---

## 2. 系统分层架构

```text
+-------------------------------------------------------------------+
|  UI 层（Claude 风格极简界面 / 可选薄桌面壳）  &   CLI（终端快捷命令）  |
+-------------------------------------------------------------------+
                                 |
                         Local Admin API
                                 v
+-------------------------------------------------------------------+
|                     Core Daemon（单二进制）                         |
|  1. API Gateway & Key Auth (:8787)                                |
|     - Bearer Key 校验 / 路由别名 (active -> 当前模型)               |
|     - 流式 SSE 透明透传 + Usage / TTFT / tok/s 实时采集落库          |
|  2. Single-Active Scheduler（单活 & 时间换空间调度器）               |
|     - 互斥锁：同一时刻仅允许一个 GPU 引擎驻留显存                     |
|     - Phase 2: 收到多模态 API 请求 -> 卸载 LLM -> 跑多模态 -> 恢复   |
|  3. Runtime & Mirror Downloader（PCL 式内核与镜像下载器）            |
|     - 硬件检测 (nvidia-smi / VRAM) + ModelScope/HF-Mirror/GitHub源 |
|  4. Telemetry & Metrics Store (SQLite)                            |
|     - Token 统计（日/周/累计、Input/Cache/Output）、TPS、Key 日志    |
+-------------------------------------------------------------------+
         |                       |                       |
         v (Phase 1)             v (Phase 2)             v (Phase 2)
  [llama-server.exe]      [Audio Adapter]        [ComfyUI Adapter]
  127.0.0.1:18080         CosyVoice/SenseVoice   Image / Video API
  (GGUF LLM 推理)          (TTS / ASR)            (FLUX / Qwen-Image / Wan)
```

---

## 3. 核心接口契约（面向本地 Harness）

### 3.1 OpenAI 兼容网关（固定端口 `127.0.0.1:8787`）

- `GET  /v1/models` — 返回当前激活模型及动态别名 `active`
- `POST /v1/chat/completions` — 透传至 `llama-server`，自动校验 `Authorization: Bearer sk-local-...`；拦截响应 `usage` 与 `timings`（`prompt_per_second`、`predicted_per_second`）写入 SQLite
- `POST /v1/embeddings` — （后续）本地向量模型透传
- `POST /v1/audio/speech` & `/v1/audio/transcriptions` — （Phase 2）触发时间换空间调度至语音引擎
- `POST /v1/images/generations` — （Phase 2）触发时间换空间调度至 ComfyUI 生图模板
- `POST /v1/videos/generations` — （Phase 2）异步任务队列，触发 ComfyUI 生视频模板

### 3.2 本地管理接口（供 Web UI 与 CLI 共用）

- `GET  /api/system/hardware` — GPU 型号、显存实时占用、驱动/CUDA 状态
- `GET  /api/models` — 本地模型列表与运行状态
- `POST /api/models/{id}/start` — 单活切换并启动模型（支持传入 `ctx_size`、`thinking` 等覆盖参数）
- `POST /api/models/stop` — 停止当前模型，彻底释放显存
- `POST /api/models/benchmark` — 对当前激活模型发起短测，返回 `prompt_tok_s` / `gen_tok_s` / `ttft_ms`
- `GET/POST/DELETE /api/keys` — API Key 增删改查、启停与复制配置
- `GET  /api/stats/tokens` — 返回对标 `agy_token_shower` 的顶部 KPI、7 行活动矩阵、模型/Key 分布与速度汇总

---

## 4. 引擎适配器抽象（Engine Adapter）

所有后端统一实现同一契约，保证一期到多模态的平滑扩展：

```text
EngineAdapter:
  - ID() / Category()       # "llama_cpp" / "llm" | "comfyui" / "image" | "video" | "audio"
  - IsInstalled() / Install(mirror)
  - Start(modelConfig) -> internalBaseURL
  - Stop()                  # 强制确认进程退出与 VRAM 释放
  - Health() -> Ready / Loading / Stopped
  - ProxyRequest(req) -> resp + UsageMetrics
```

---

## 5. 目录规范

```text
LLM_local/
├── docs/                  # REQUIREMENTS.md（需求活文档）、ARCHITECTURE.md（架构设计）
├── config/                # 配置示例（models.example.json）
├── scripts/               # 辅助下载与快速启动脚本（阶段过渡用）
├── cmd/                   # （待建）路线 B 主程序与 CLI 入口
├── web/                   # （待建）Claude 风格极简前端
└── data/                  # 本地私有数据（.gitignore 忽略）
    ├── config.json        # 本机生效配置
    ├── runtimes/          # 推理内核（llama.cpp 等）
    ├── models/            # 本地模型权重（gguf / comfyui / audio）
    ├── downloads/         # 临时下载压缩包
    └── logs/              # 进程运行日志
```
