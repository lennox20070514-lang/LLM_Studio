# LLM Station — 轻量本地 AI 管理与 API 工作站（v0.1）

面向本地 Agent Harness（Claude Code / CC Switch / Codex / OpenCode / 任意 OpenAI & Anthropic 客户端）的极简本地大模型桌面工作站。

## 启动方式

1. **桌面应用（推荐，无黑框窗口）**：直接双击项目根目录的 **`LLM Station.exe`**（可右键固定到任务栏或发送到桌面快捷方式）。
2. **命令行/浏览器模式**：运行 `.\scripts\start-station.ps1`，浏览器访问 `http://127.0.0.1:8787`。
3. **重新打包启动器**：运行 `.\scripts\build-app.ps1` 即可秒级重编 `LLM Station.exe` 与图标。

## 接入任意客户端 / CC Switch

- **Base URL**：`http://127.0.0.1:8787` 或 `http://127.0.0.1:8787/v1`（自动兼容双 `/v1/v1/` 与多协议）
- **Model**：统一填写 `local`
- **API Key**：在界面 `API Keys` 页点击复制图标获取 `sk-local-...`
- **原生支持协议**：OpenAI Chat (`/v1/chat/completions`) · Anthropic Messages (`/v1/messages` + `count_tokens`) · OpenAI Responses (`/v1/responses`)

## 目录结构

```text
LLM_local/
├── LLM Station.exe        # 双击即开的原生无黑框桌面入口（Edge WebView2）
├── server/                # uv 管理的轻量 FastAPI 后端、桌面壳、镜像检索下载器与 SQLite
├── web/                   # 零构建 Claude 风格极简前端
├── launcher/              # 原生 Windows 启动器源码（Launcher.cs）
├── assets/                # 应用图标（icon.ico）
├── scripts/               # build-app.ps1 / start-station.ps1 / make_icon.py / download.py
├── docs/                  # REQUIREMENTS.md（活文档）、ARCHITECTURE.md
└── data/                  # 本机私有数据（.gitignore 忽略，全目录自包含）
    ├── station.db         # SQLite（设置、API Keys、Token 与 tok/s 统计）
    ├── runtimes/llama.cpp/# llama-server.exe + CUDA 13.5 运行时 DLL
    ├── models/gguf/       # 本地 GGUF 模型权重
    └── logs/              # gateway.log & llama-server.log
```
