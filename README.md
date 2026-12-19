# LLM_local — LLM Station 本地 AI 工作站

面向个人本地 Agent Harness 的极简本地大模型管理与 OpenAI 兼容 API 工作站（内置镜像源、预设零配置、显存感知调度、一键管理 API Keys、用量统计与实测 `tok/s`）。

## 启动工作站

```powershell
.\scripts\start-station.ps1
```

启动后直接打开：
- 管理面板：`http://127.0.0.1:8787`
- OpenAI 兼容入口：`http://127.0.0.1:8787/v1`（Model 统一填 `local`，在 `API Keys` 页复制 Key 即可）

## 目录结构

```text
LLM_local/
├── docs/                  # REQUIREMENTS.md（需求活文档）、ARCHITECTURE.md（架构设计）
├── server/                # uv 管理的轻量 FastAPI 后端（进程调度、网关代理、SQLite、下载器）
├── web/                   # 零构建 Claude 风格极简前端
├── config/                # 配置模板
├── scripts/               # start-station.ps1 / start-qwen.ps1 / download.py
└── data/                  # 本机私有数据（.gitignore 忽略，完全自包含）
    ├── station.db         # SQLite（设置、API Keys、Token 与 tok/s 统计）
    ├── runtimes/llama.cpp/# llama-server.exe + CUDA 运行时 DLL
    ├── models/gguf/       # 本地 GGUF 模型权重
    └── logs/              # 推理内核日志
```

## 文档索引

- 需求活文档：[docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)
- 技术架构草案：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
