# LLM Station — 轻量本地 AI 管理与 API 工作站

面向本地 Agent Harness（Claude Code / CC Switch / Codex / OpenCode / 任意 OpenAI & Anthropic 客户端）的极简单文件便携本地大模型桌面工作站。

## 开箱即用（独立整包 `.exe`）

1. **发给别人 / 本机直接使用**：直接运行单文件整包 **`dist\LLM Station.exe`**（或项目根目录已同步拷贝的 **`LLM Station.exe`**）——**免装 Python、免装 `uv`、免装 CUDA Toolkit**，原生 Win11 无边框圆角窗口，无黑框。
2. **首次在新电脑运行**：
   - 自动在 `.exe` 同级生成便携 `./data/` 目录；
   - 自动探测显卡与驱动，在「模型」页顶部给出 **`一键安装`** 按钮自动拉取并校验匹配的 `llama.cpp` 内核（支持 CUDA 13.5 / CUDA 12.4 / Vulkan / CPU，内置国内加速镜像）；
   - 点击右上角 `+` 即可从 12 款核验精选目录或在线检索直接下载千问等 GGUF 模型。
3. **无界面命令行模式**：`.\LLM Station.exe --server`（或开发态 `.\scripts\start-station.ps1`）。
4. **重新打包独立整包**：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-portable.ps1
```

## 接入任意客户端 / CC Switch

- **Base URL**：`http://127.0.0.1:8787` 或 `http://127.0.0.1:8787/v1`（自动兼容双 `/v1/v1/` 与多协议）
- **Model**：统一填写 `local`
- **API Key**：在界面 `API Keys` 页点击复制图标获取 `sk-local-...`
- **原生支持协议**：OpenAI Chat (`/v1/chat/completions`) · Anthropic Messages (`/v1/messages` + `count_tokens`) · OpenAI Responses (`/v1/responses`)

## 目录结构

```text
LLM_local/
├── LLM Station.exe        # 单文件独立便携整包（与 dist\LLM Station.exe 一致）
├── llm_station.py         # PyInstaller 独立整包入口
├── server/                # FastAPI 网关、桌面壳、路径层、llama.cpp 自动安装器、镜像检索下载器、SQLite
├── web/                   # 零构建 Claude 风格极简前端（打包内嵌进 exe）
├── assets/                # 应用图标（icon.ico）
├── scripts/               # build-portable.ps1（单文件整包）/ build-app.ps1（本机轻壳）/ make_icon.py
├── docs/                  # REQUIREMENTS.md（活文档）、ARCHITECTURE.md
└── data/                  # 便携数据目录（.gitignore 忽略，随 exe 同级目录自动创建）
    ├── station.db         # SQLite（设置、API Keys、Token 与 tok/s 统计）
    ├── runtimes/llama.cpp/# 自动下载管理的 llama-server.exe + CUDA/Vulkan DLL
    ├── models/gguf/       # 本地 GGUF 模型权重
    └── logs/              # gateway.log & llama-server.log
```
