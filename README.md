# LLM_local — 轻量本地 AI 管理与 API 工作站

面向个人本地 Agent Harness 的极简本地大模型管理与 API 网关工作站（目标体验对标 PCL：内置镜像源、预设自动配置、单活互斥、一键发 Key、时间换空间支持多模态扩展）。

## 文档索引

- 需求文档（活文档）：[docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)
- 技术架构草案（路线 B）：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 配置示例：[config/models.example.json](config/models.example.json)

## 目录结构

```text
LLM_local/
├── docs/                  # 需求活文档与技术架构
├── config/                # 配置模板
├── scripts/               # 多线程下载器与快速启动脚本
├── cmd/                   # (预留) 路线 B 后端与 CLI 源码
├── web/                   # (预留) 极简 Web UI 前端
└── data/                  # 本机运行时、模型权重与日志（已加入 .gitignore）
    ├── runtimes/llama.cpp/
    └── models/gguf/
```

## 快速启动本地千问（Phase 1 过渡脚本）

在正式桌面/网关应用开发完成前，可直接使用内置脚本启动已下载的千问模型：

```powershell
# 启动 Qwen3.5-9B（默认 32K 上下文，关闭思考，适合轻量 Harness 任务）
.\scripts\start-qwen.ps1 -Model 9b

# 启动 Qwen3.5-9B 并开启思考模式
.\scripts\start-qwen.ps1 -Model 9b -Think

# 启动 Qwen3-14B（默认 16K 上下文，开启思考）
.\scripts\start-qwen.ps1 -Model 14b -Think

# 指定本地测试 API Key 与端口
.\scripts\start-qwen.ps1 -Model 9b -Port 18080 -ApiKey "sk-local-test"
```

启动后即可通过 OpenAI 兼容接口访问：`http://127.0.0.1:18080/v1`（自带 `/metrics` 与实时 `tok/s` 统计）。
