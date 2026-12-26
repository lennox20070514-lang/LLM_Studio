# LLM Studio — 轻量本地 AI 管理与 API 工作站

面向本地 Agent Harness（Claude Code / CC Switch / Codex / Gemini CLI / Cursor / Cline / Cherry Studio / Open WebUI / 任意主流大厂客户端）的极简单文件便携本地 AI 桌面工作站。

## 开箱即用（独立整包 `LLM Studio.exe`）

1. **单文件直接运行**：双击 **`dist\LLM Studio.exe`**（或项目根目录的 **`LLM Studio.exe`**）——**免装 Python、免装 `uv`、免装 CUDA Toolkit**，原生 Win11 无边框圆角窗口，纯离线首屏零延迟，免梯子直连国内镜像。
2. **首次在新电脑运行**：
   - 自动在 `.exe` 同级生成便携 `./data/` 目录（WebView2 临时缓存自动隔离在 `%LOCALAPPDATA%\LLMStudio\webview`，避免 OneDrive/桌面同步锁死）；
   - 自动探测显卡与驱动，在 `语言 / 语音 / 图像 / 视频` 各子页缺失内核时自动展示 **`一键安装`** 条（`llama.cpp`、`stable-diffusion.cpp`、`sherpa-onnx`，均内置多路国内加速镜像）；
   - 点击右上角 `+` 可直接下载 **108 套开箱即用一键组合包**（37 款语言模型 + 30 套生图包 + 15 套 Wan 文生/图生视频包 + 26 套中英语音 TTS/ASR 包），也支持全模态无限滚动搜索与 **「本地导入」**（零复制扫描已有 `.gguf` / LM Studio / Ollama / SDXL / FLUX / Wan / `sherpa-onnx` 目录）；
   - 点击顶栏 `↓` 打开 **下载管理**，支持实时查看进度与速度、**暂停 / 断点续传**与**随时取消**；
   - 左侧边栏内置独立 **对话** 全屏工作台（`对话 / 生图 / 视频 / 语音`），支持轻量代码/文档附件、生图参考图/图生图、Wan 2.2/2.1 图生视频，以及分组音色/语速/麦克风实时录音的现代语音工作台；关闭窗口默认最小化到 Windows 11 现代圆角系统托盘，本地网关继续在后台运行。
3. **自动更新**：启动后后台静默检查 [GitHub Releases](https://github.com/lennox20070514-lang/LLM_Studio/releases)，有新版时可在「设置」底部一键无损原地升级（`./data/` 内全部模型、Key 与统计数据完整保留）。
4. **命令行 / 无界面模式**：`.\LLM Studio.exe --server`（或开发态 `.\scripts\start-station.ps1`）。
5. **重新打包独立整包**：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-portable.ps1
```

## 接入任意客户端 / CC Switch

- **Base URL**：`http://127.0.0.1:8787` 或 `http://127.0.0.1:8787/v1`（自动兼容双 `/v1/v1/`、Azure、通义、智谱、豆包等多厂商路径）
- **Model**：统一填写 `local`
- **API Key**：在界面 `API Keys` 页点击复制图标获取 `sk-local-...`（管理后台严格限制仅本机同源访问，开启局域网访问仅暴露鉴权后的 AI 网关）
- **原生支持协议**：
  - OpenAI Chat (`/v1/chat/completions`) · OpenAI Responses (`/v1/responses`) · Embeddings (`/v1/embeddings`)
  - Anthropic Messages (`/v1/messages` + `count_tokens`)
  - Google Gemini (`/v1beta/models/*:generateContent` / `:streamGenerateContent` / `:countTokens`)
  - Ollama 原生 (`/api/tags` / `/api/chat` / `/api/generate` / `/api/ps` / `/api/show`，本机免 Key 直连)
  - Azure OpenAI (`/openai/deployments/{id}/*`) · 通义/智谱/火山方舟兼容路径与思考字段
  - 多模态接口：Images (`/v1/images/generations`) · Videos (`/v1/videos/generations`) · Audio (`/v1/audio/speech` & `/v1/audio/transcriptions`)

## 目录结构

```text
LLM_local/
├── LLM Studio.exe         # 单文件独立便携整包（与 dist\LLM Studio.exe 一致）
├── llm_station.py         # PyInstaller 独立整包入口
├── .github/workflows/     # release.yml（推 v* Tag 自动构建并发布 GitHub Release）
├── server/                # FastAPI 网关、桌面壳、路径层、内核安装器、下载器、自动更新、SQLite
├── web/                   # 零构建 Claude 风格极简前端（打包内嵌进 exe）
├── assets/                # 应用图标（icon.ico）
├── scripts/               # build-portable.ps1 / start-station.ps1 / make_icon.py
├── docs/                  # REQUIREMENTS.md（活文档）、ARCHITECTURE.md
└── data/                  # 便携数据目录（.gitignore 忽略，随 exe 同级目录自动创建）
```

## 开源协议与赞赏

本项目采用 [MIT License](LICENSE) 开源免费发布，无广告、无订阅、无任何功能限制。

如果你觉得 LLM Studio 帮到了你，欢迎在应用内「设置 → 赞赏」请作者喝杯咖啡，或给仓库点一个 Star 支持持续更新！
