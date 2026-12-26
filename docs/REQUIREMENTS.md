# 本地 AI API 工作站 — 需求文档（活文档）

> **项目定位**：面向个人本地 Agent Harness 与大众本地部署场景的极简、轻量化本地 AI 管理与 API 工作站（目标体验对标 **PCL 启动器**：内置镜像源、预设自动配置、零环境折腾、拿到就能跑）。  
> **文档状态**：活文档（持续迭代，后续新增/变更需求均在本文件登记与追踪）  
> **创建日期**：2026-12-19  
> **最后更新**：2026-12-25（`v1.3 / App v0.6.0`）  
> **研发策略**：**全项目目录自包含统一管理 + 先跑通与 Mock 调 UI，暂不急于打包 `.exe`；后续再向轻量原生分发形态演进**

---

## 0. 产品愿景与边界

- **核心定位**：把本机算力（当前参考硬件：RTX 5070 Ti Laptop 12 GB VRAM / 32 GB RAM）打包成一个**稳定、简明、即开即用的本地 API 工作站**，首要服务于个人本地 Agent Harness（把轻量推理、分类、提取、工具调用等“小模型与大模型无明显差距”的任务低成本留在本地执行）。
- **设计哲学**：
  - **拒绝臃肿**：不像 LM Studio 那样堆砌大量用不到的功能；最多在后续按需提供一个极简对话测试小窗，不做重型全能聊天软件。
  - **PCL 式开箱即用**：内置国内友好镜像源（ModelScope / HF-Mirror / GitHub 加速），自动检测硬件与显存、预设好推理参数与运行环境，不让用户自己折腾 CUDA / 运行时版本。
  - **单活互斥、时间换空间**：同一时间只运行一个主力模型；未来接入多模态时，通过自动下线文本模型 → 拉起多模态推理 → 返回结果并按需恢复的方式，让 12 GB 显存设备也能提供完整多模态 API。

---

## 1. 环境与运行时自动管理（预设优先）

- **零手动配置环境（✅ v0.8 完整实现）**：像 PCL 自动管理 Java 一样，软件内置 `llama.cpp` 硬件感知自动安装器（[runtime_installer.py](file:///c:/Lennox/LLM_local/server/runtime_installer.py)）：
  - 启动自动检测 GPU 与 CUDA 驱动版本，智能推荐并一键安装匹配内核（`CUDA 13.5` / `CUDA 12.4` / `Vulkan` / `CPU`）；
  - 内置 GitHub 国内加速镜像（`ghfast.top` / `gh-proxy.com` + 官方源回退）多线程断点下载、自动解压与 `--version` 实测校验；
  - 已安装内核时界面零干扰自动隐藏提示条，也可在「设置 → 硬件与运行环境」随时切换后端或更新重装。
- **PCL 式下载管理与任务取消（✅ v0.9 新增）**：
  - 顶栏右侧（显存条左侧）内置极简 `↓` 下载管理按钮（有活动任务时实时展示百分比），点击展开统一浮层查看全部模型、`llama.cpp` 内核与应用更新包的下载进度、速度与体积。
  - 支持**随时取消任意卡死或不需要的下载任务**（立即中断 HTTP 流并清理 `.part*` 碎片），支持一键清空已完成记录。
- **在线搜索智能排序 & 本地模型删除（✅ v0.9 新增）**：
  - 在线检索 GGUF 时按「知名量化发布源（`Qwen / unsloth / bartowski / ggml-org` 等）+ 本机显存适配度」智能加权排序，避免冷门超大魔改权重排在前面。
  - 本地模型卡片右侧补齐极简垃圾箱图标（二次点击确认防误删），可随时安全停服并清理不需要的 `.gguf` 释放磁盘。
- **GitHub Releases 自动更新与发版（✅ v0.9 新增）**：
  - 品牌与仓库名正式统一为 **`LLM Studio`**（`LLM Studio.exe`），版本号 `v0.2.0`。
  - 新增 `.github/workflows/release.yml`：推 `v*` Tag 自动构建单文件 `LLM Studio.exe` + `SHA256SUMS.txt` 并发布 GitHub Release。
  - 应用启动后台静默检查更新（有新版时左下角 `设置` 亮小圆点），`设置` 底部「关于」栏支持手动检查与一键无损原地升级（`./data/` 100% 保留）；Buy Me a Coffee 赞赏入口预留后续接入。
- **硬件自检与量化推荐**：
  - 自动探测本机 GPU 型号、显存容量、驱动支持的 CUDA/Vulkan 版本及系统内存。
  - 根据显存自动匹配合适的运行时版本，并在下载模型时对量化版本给出直观适配标记（如适配 / 偏紧 / 溢出）。
- **全目录自包含与统一纳管**：所有运行时、模型权重、依赖环境、配置、日志默认统一收口在项目目录内（`./data/`），由本 App 按统一目录规范管理；「设置」页允许自定义模型下载路径（默认使用本体系完整目录）。
- **环境管理支持 `uv` 统一管理/打包**：涉及 Python 运行环境或后续多模态依赖时，可由 `uv` 统一隔离、管理与打包；前期开发优先跑通，**不急于打包为 `.exe`**。
- **内置镜像源与下载器（✅ v0.7 完善）**：
  - 内置可切换下载源：**ModelScope 魔搭（默认国内优先）**、**HF-Mirror**、**Hugging Face 官方**，下载失败时自动回退其他可用镜像源。
  - 镜像延迟不写死固定值，启动后异步真实测速并支持设置页随时手动「测速」。
  - `+` 添加弹窗内置 12 款已核验单文件 GGUF 精选语言模型（覆盖 2B–30B MoE），同时支持关键词实时在线检索与 `owner/repo` 直查下载。

---

## 2. 本地文本大模型管理（第一阶段核心）

- **底层引擎**：基于 **`llama.cpp`（`llama-server`）** 独立子进程管理。
- **单活运行控制**：
  - 清晰列出本机已下载模型（名称、参数/量化、体积、状态）。
  - 一键启动 / 停止 / 切换模型；切换时自动终止上一个 `llama-server` 进程，**确保显存 100% 彻底释放**。
- **侧栏与页面极简结构（✅ v0.5 定稿）**：
  - 左侧边栏仅保留 **3 个主导航 + 1 个底部设置**：`模型`、`API Keys`、`用量统计`，底部仅留 `设置`。
  - `模型` 页顶部集成「智能模态」开关与 `+` 下载入口，内部以子标签切换 `语言 / 语音 / 图像 / 视频`；Base URL 与 Key 统一归口在 `API Keys` 页，不在模型页重复展示。
  - `设置` 页集中管理：浅色/深色外观主题、模型下载路径（默认项目内完整目录，允许自定义与一键恢复默认）、镜像源切换、硬件与内核信息。
  - 顶栏极致精简：左侧仅留运行状态与停止按钮（不展示 `32K · 快速` 等无效小字），右侧仅留显存条。
- **模型卡片极简呈现（✅ v0.5 细化）**：
  - 省略文件名、量化后缀、静态标签及 `未启用` 等冗余状态牌；运行中仅显示 `运行中` 绿标，未启用则留白；每张模型卡片仅保留**模型名、显存占用估算、输出速度（`tok/s` 预估；运行/测速后自动替换为真实均值）**与启停按钮。
  - `模型` 页右上角统一提供 **`+`** 极简添加/下载入口，随当前子标签（语言 / 语音 / 图像 / 视频）调用当前选定镜像源拉取模型。
- **常用运行参数（简明可控，不堆砌冷门选项）**：
  - **上下文长度（Context Length，✅ v0.7）**：默认收起展示 `64K ›`，点击展开 12 档细粒度胶囊滑条（`4K`–`256K`），支持自由输入 `1`–`256K` 并点击应用生效；`llama-server` 默认采用 `-np 1` 单槽位以最大化个人机器的上下文容量（适配 Claude Code 等 38K+ 系统提示词场景）。
  - **思考开关（Thinking Toggle）**：针对 Qwen3 / Qwen3.5 等双模式模型，一键开关深度思考（覆盖 OpenAI 与 Anthropic `/v1/messages` 协议，0 秒热生效）。

---

## 3. 面向本地 Harness 的统一网关与 Key 管理

- **全生态高兼容统一网关（✅ v0.6 强化）**：
  - 固定入口 `http://127.0.0.1:8787`（或 `http://127.0.0.1:8787/v1`，网关自动归一化双 `/v1/v1/` 与缺省 `/v1` 路径）。
  - 同时原生兼容 **OpenAI Chat (`/v1/chat/completions`)**、**Anthropic Messages (`/v1/messages`、`/v1/messages/count_tokens`，适配 Claude Code / CC Switch)**、**OpenAI Responses (`/v1/responses`，适配 Codex / CC Switch)**、`/v1/completions`、`/v1/embeddings` 与 `/v1/models/{id}`。
  - 同时兼容 `Authorization: Bearer`、`x-api-key`、`api-key`、`x-goog-api-key` 与 `?key=` 鉴权方式；给任意工具只需填「地址 + 模型名 + API Key」即可直连。
- **API Keys 管理（✅ v0.6 细化）**：
  - 页面统一命名 **`API Keys`**；Key 代表**整个工作站**，申请时不拆分作用域；名称右侧配极简铅笔图标支持行内改名（回车或失焦保存）。
  - 格式：`sk-local-<24位随机字符>`；界面默认永久遮罩显示，保留一键**复制**、启停熔断、删除与按 Key 统计调用/Token 消耗；标题栏保留 **「局域网访问」** 开关（默认关闭）。
- **思考开关与上下文联动（✅ 已定稿）**：
  - **思考开关 0 秒热生效**：网关在转发请求时按面板开关动态注入 `enable_thinking: true/false`（默认尊重请求体显式传参，面板支持“强制覆盖”），无需重启 `llama-server`。
  - **上下文长度变更**：切换档位时网关自动平滑重启 `llama-server`（2–4 秒）并给出轻状态反馈。
- **UI 视觉与交互规范**：
  - **字体与审美参考 Claude**：标题与正文参考 Claude 的温润阅读排版与克制留白（衬线/人文无衬线搭配、等宽字体展示 Key/URL/速度指标，提供温润浅色与深炭色主题）。
  - **极简直观**：界面一看就懂，**严禁堆砌大段小字解释说明、教程文案或冗长提示语**。
  - **强交互反馈**：点击复制、切换模型、启停服务、开关思考模式均需提供干净利落的即时微交互反馈（状态脉冲点、按钮态切换、轻 Toast 确认、加载进度条）。

---

## 4. 阶段规划：先文本，再多模态

- **Phase 1（当前首要目标）**：
  - 完成项目规范化搭建与需求/架构文档沉淀。
  - 本地就位 `llama.cpp` CUDA 运行时与千问最新最强 8B 档（`Qwen3.5-9B`）及 14B 档（`Qwen3-14B`）模型（均收纳在项目内 `data/` 目录）。
  - **后续开发节奏（待用户指示后启动）**：
    1. UI 与联调并行推进：可先用 **模拟网关（Mock Gateway）** 搭出极简 UI 原型，按用户实时指挥快速打磨字体、交互反馈与布局；
    2. 一起讨论敲定 **Key 与 Base URL** 的具体设计方案；
    3. 优先保证真实底层能稳稳跑起来，暂不急于打包成 `.exe`，待功能与界面磨顺手后再做最终分发打包。
- **Phase 2+（多模态与 PCL 化完善）**：
  - 引入镜像源模型广场、一键安装/升级内核、硬件自检推荐。
  - 按模块接入语音、图像、视频推理能力。

---

## 5. 多模态扩展与“时间换空间”工作站调度

- **清晰分栏管理**：界面按能力域清晰划分，互不干扰：
  - **语言推理（LLM）**：`llama.cpp`
  - **语音（Audio / TTS & ASR）**：如 CosyVoice 2 / Fish Speech / SenseVoice / faster-whisper
  - **图像生成（Image）**：如 ComfyUI（FLUX / Qwen-Image）
  - **视频生成（Video）**：如 ComfyUI（Wan 2.1 / 2.2）
- **智能模态与 Harness 无感自动调度（✅ v0.5 明确分工）**：
  - **大脑与执行分工**：工作站本体**不再额外套一层路由 AI** 以保持极致轻量——**意图决策由 Harness 里的 LLM 通过 Tool Call / MCP 完成**（如用户直接在 Harness 下达“画一张图”指令，LLM 自动调用本工作站对应 API），用户全程**无需打开本软件手动切换模型**。
  - **工作站网关确定性显存调度**：各模态（语音 / 图像 / 视频）支持指定默认模型；当外部 API 请求到达时：
    1. **目标模型已驻留或剩余显存充足**：直接并行推理，不卸载当前 LLM；
    2. **剩余显存不足 + 「智能模态」开启**：网关后台静默卸载当前占显存的 LLM → 拉起目标多模态引擎执行并返回结果 → 惰性恢复先前 LLM（连续多次多模态调用不反复折腾装卸，待下一条文本请求到来再自动拉回 LLM）；
    3. **剩余显存不足 + 「智能模态」关闭**：拒绝抢占并明确返回显存不足错误。

---

## 5.5 用量统计面板与输出速度（`tokens/s`）监控

- **Token 消耗统计面板（参考本机 `agy_token_shower` 风格）**：
  - 参考实现：[`agy_token_shower`](file:///C:/Lennox/Git_Repository/AItools/agy_token_shower/README.md)
  - **顶部核心指标胶囊条**：累计 Token 数（`Input + Cache Read + Output`）、单日峰值、累计调用次数、KV 缓存命中率、**平均/实时输出速度（`tokens/s`）**。
  - **活动热度矩阵**：7 行小方格矩阵，支持 `每天 / 每周 / 累计总量` 切换；悬停/点击查看该周期 `Input / Cache / Output`、缓存命中率、调用次数与平均生成速度。
  - **按模型 & 按 Key 分布**：清晰呈现各本地模型与各把 Key 的消耗占比与 KV 命中率。
- **速度监控与测速栏（`tokens/s`）**：
  - 每次实际推理请求实时记录并展示 **Decode 生成速度（`tok/s`）**、**Prefill 提示词处理速度（`tok/s`）** 与 **首字延迟（TTFT）**。
  - 界面内置直观的 **输出速度显示栏 + 一键测速按钮**，一键跑标准短测即可直观看到当前模型在本机配置下的真实吞吐表现。

---

## 6. 项目规范化与文档维护约定

- **活文档机制**：本文件 `docs/REQUIREMENTS.md` 为项目唯一需求单一事实来源（Single Source of Truth）。每次新增想法、调整优先级或变更交互细节，均在此同步更新并在文末登记变更记录。
- **仓库与数据分离**：
  - 源码、文档、脚本、配置模板纳入 Git 版本管理。
  - 模型权重（`.gguf` 等）、运行时二进制、数据库与日志统一隔离在 `data/`（已加入 `.gitignore`）。
- **设计参考索引**：
  - 统计面板风格参考：[`agy_token_shower/src/template.html`](file:///C:/Lennox/Git_Repository/AItools/agy_token_shower/src/template.html)
  - 交互与排版参考：Claude 桌面/网页端（温润字体、极简信息密度、零废话文案、敏捷状态反馈）
  - 启动器易用性参考：PCL2（内置镜像、自动装核、开箱即用）

---

## 变更记录（Changelog）

| 日期 | 版本 | 变更内容 |
| :--- | :--- | :--- |
| `2026-12-26` | `v1.7` | **MIT 开源协议 + PCL 风格礼貌赞赏系统 + 小红书首发图文套装**：<br>1. 根目录补齐 [LICENSE](file:///c:/Lennox/LLM_local/LICENSE)（MIT License）并更新 [README.md](file:///c:/Lennox/LLM_local/README.md)；<br>2. 「设置」底部关于栏 `日志` 左侧新增常驻 **`赞赏`** 入口，内置裁剪干净的双端离线二维码（[sponsor_wechat.png](file:///c:/Lennox/LLM_local/web/sponsor_wechat.png) 微信赞赏 + [sponsor_alipay.png](file:///c:/Lennox/LLM_local/web/sponsor_alipay.png) 支付宝）；<br>3. 落地 PCL 风格礼貌里程碑弹窗（[db.py](file:///c:/Lennox/LLM_local/server/db.py)）：需同时满足使用 ≥ 3 天且累计调用 ≥ 50 次 / Token ≥ 100K / 启动模型 ≥ 10 次，仅在冷启动空闲态温和弹出并展示真实本地用量；提供 **`我已赞赏`**（永久关闭不再提醒，仅保留设置入口）与 **`残忍拒绝`**（14 天冷却）；<br>4. 实拍应用界面并制作一套 6 张 3:4（`1080×1440`）小红书开源首发封面/功能配图与合规预审文案，统一备份于 `xhs/`。 |
| `2026-12-26` | `v1.6` | **高定前端 UI 视觉升级 + 自更新无缝自动重启根治修复**：<br>1. **高定前端视觉与交互（[ui-kit.js](file:///c:/Lennox/LLM_local/web/js/ui-kit.js)）**：零外部 CDN 落地 Sonner 级 3D 堆叠弹簧提示（语义图标、悬停展开、右滑消隐）、NumberFlow 里程表纵滚数字（显存/测速/实时 `tok/s`/用量 5 项 KPI）、全站物理弹簧滑动分段胶囊、Floating UI 视口防裁切浮层、顶边微光与无箭头纤细滚动条；<br>2. **彻底根治自动更新覆盖后重启弹出“找不到模块/路径”报错（[updater.py](file:///c:/Lennox/LLM_local/server/updater.py)）**：拉起独立更新器前彻底清除 PyInstaller `--onefile` 注入的 `_PYI_*` / `_MEI*` / `sys._MEIPASS` 环境变量（防止新版 exe 继承已销毁旧临时解压目录导致启动崩溃）；废弃无窗口下易失灵的 `bat + timeout`，改为 UTF-8 PowerShell 独立更新脚本，精准等待 PyInstaller 外壳与 Python 双进程完全退出、带 `.old` 备份与失败自动回滚原子替换、更新前先清理托盘图标防幽灵残留、完成后原目录无缝拉起新版 exe 并留存 `data/logs/updater.log`。 |
| `2026-12-26` | `v1.5` | **内置一键可用模型库翻倍扩充至 108 套（免梯子全镜像实测通过）**：<br>1. **语言模型 `20 → 37` 款**：新增 `Qwen3.5-0.8B / 2B`、`Qwen3-1.7B / 32B`、`QwQ-32B`、`Qwen2.5-14B`、`GLM-4-9B-0414`、`GLM-Z1-9B`、`GPT-OSS-20B MoE`、`DeepSeek-R1-Llama-8B / Qwen-32B`、`Phi-4 14B`、`Gemma 3 1B / 27B`、`Devstral-Small 24B`、`Mistral-Small-3.1 24B`、`Llama-3.2-1B`，覆盖 1 GB 核显超轻到 20 GB 旗舰；<br>2. **图像一键包 `14 → 30` 套**：新增 `FLUX.2 Klein 4B/9B Q8`、`Z-Image-Turbo Q6`、`FLUX.1 schnell/dev Q8`、`FLUX.1 Kontext Q6`、`Qwen-Image-Edit 指令修图`、`Qwen-Image Q4`、`RealVisXL V5.0 / Lightning`、`DreamShaper XL Turbo`、`NoobAI XL 1.1`、`Illustrious XL`、`Playground v2.5`、`Animagine XL 3.1`、`DreamShaper 8 LCM`（2 GB 极速），并将 `ae.safetensors` 切至免鉴权国内镜像源避免 403；<br>3. **视频一键包 `8 → 15` 套**：新增 `Wan 2.2 TI2V 5B`（Q2/Q5）、`Wan 2.1 T2V 14B`（Q4_K_M）以及支持 `--clip_vision` 的 **Wan 2.1 I2V 14B 图生视频**（480P/720P Q3/Q4）；<br>4. **语音一键包 `15 → 26` 套**：新增 7 套 TTS（VITS 中文 WNJ / Unity / 30MB 极轻 AISHELL3 / 二次元角色音、Piper 英式女男声）与 4 套 ASR（Whisper Large v3 / Medium / Tiny、Paraformer 中文高精度）。 |
| `2026-12-25` | `v1.4` | **全大厂多协议网关兼容 + 多环境防白屏/防卡死全面加固 + Win11 现代圆角托盘菜单**：<br>1. **全大厂 API 协议兼容（[protocols.py](file:///c:/Lennox/LLM_local/server/protocols.py)）**：在原有 OpenAI Chat / Anthropic Messages / OpenAI Responses 基础上，新增完整 **Google Gemini API**（`/v1beta/models/*:generateContent`、`:streamGenerateContent?alt=sse`、`:countTokens`、`:embedContent`，支持 `systemInstruction`、`functionDeclarations`/`functionCall`、`thinkingConfig`、`x-goog-api-key` 与 `?key=`）、**Ollama 原生协议**（`/api/version`、`/api/tags`、`/api/ps`、`/api/show`、`/api/chat` NDJSON、`/api/generate`、`/api/embed`，本机免 Key 直连）、**Azure OpenAI**（`/openai/deployments/{id}/*` + `api-key`）以及国内主流云厂路径与参数兼容（阿里通义 `/compatible-mode/v1/*` & `enable_thinking`、智谱 `/api/paas/v4/*` & `thinking` 字典、火山豆包 `/api/v3/*`、OpenRouter/SiliconFlow `/api/v1/*`、OpenAI `max_completion_tokens` & `reasoning_effort`）；<br>2. **彻底排查并根治其他机器偶发白屏/无响应的 6 类根因**：移除 `index.html` 阻塞国内网络的 Google Fonts 外链改为全离线瞬时首屏；为 WebView2 注入 `--no-proxy-server`（防 Clash/死代理劫持 `127.0.0.1`）及 `--disable-features=CalculateNativeWinOcclusion` / `--disable-renderer-backgrounding`（防最小化到托盘或休眠恢复后合成器卡死白屏）；将 WebView2 易锁缓存迁至 `%LOCALAPPDATA%\LLMStudio\webview`（避开 OneDrive 桌面同步与只读目录冲突）；增加 Windows 单实例互斥锁、挂载 `CoreWebView2.ProcessFailed` 崩溃自动重载、`on_shown` 改为非阻塞 `BeginInvoke` 防 GIL 死锁；硬件遥测改为后台缓存非阻塞（`<5ms` 返回，AMD/Intel 电脑自动回退不反复拉起 `nvidia-smi`）；前端补齐请求超时、轮询防重入与启动自动重试；<br>3. **Windows 11 现代圆角托盘菜单（[tray_menu.py](file:///c:/Lennox/LLM_local/server/tray_menu.py)）**：采用 DWM 圆角、细描边、原生阴影、深浅任务栏自动适配与高 DPI 清晰排版，新增「重置窗口位置」。 |
| `2026-12-25` | `v1.3` | **独立全屏「对话」工作台 + 参考图生图/图生视频 + 现代语音工作台 + 本地模型高兼容导入（`v0.6.0`）**：<br>1. **取消顶栏小窗，升格为侧边栏独立「对话」页面**：位于左侧边栏「模型」与「API Keys」之间，配备方形下拉模型切换器（仅显示当前模态模型，直接支持启用/停用），并将尺寸/重绘/帧数参数条收纳至模型栏下方；极简清理全部冗余说明文案与热力图悬停字段（仅保留单日 Token 总数）；<br>2. **轻量 Harness 文件附件 + 参考图全链路打通**：对话模式支持点击/拖拽附加本地代码、Markdown、JSON 等文本文件作为上下文；生图模式接入 `sd-server` 原生 `/sdcpp/v1/img_gen`，支持粘贴/拖拽/点击上传参考图（`FLUX.1 Kontext`、`FLUX.2 Klein` 自动走 `ref_images` 参考图编辑，其余模型自动走 `init_image` 图生图并带重绘强度滑条），且生成结果支持一键「设为参考图」继续迭代；视频模式支持 `Wan 2.2 TI2V 5B` 附加首帧参考图实现图生视频；<br>3. **现代 AI 语音工作台重构**：告别原始数字音色框，拆分「文本转语音 / 语音转文字」双子页；TTS 配备大面积文本编辑区、按模型自动适配的可视化音色选择器（Kokoro v1.1 支持「中文女声 / 中文男声 / 英语」分组 + 命名列表 + 随机切换，默认定位中文女声；VITS 多声线提供下拉与上下/随机切音；单音色模型自动隐藏干扰项）与语速滑条；ASR 配备拖拽上传区 + 浏览器原生 16 kHz WAV 麦克风录音（零 `ffmpeg` 依赖）；<br>4. **全四模态高兼容「本地导入」（零复制 & 安全移出）**：在「添加模型」弹窗搜索栏旁新增「本地导入」入口，展示当前模态可识别格式并支持一键选择文件夹自动递归扫描（兼容单/分片 `.gguf`、LM Studio / Ollama 魔数 blob、SDXL/SD1.5 `.safetensors`/`.ckpt` 单文件、FLUX/FLUX.2/Z-Image/Qwen-Image/SD 3.5/Wan/LTX 组合目录自动配对与共享 VAE/编码器复用、以及 `sherpa-onnx` TTS/ASR 目录）；导入仅登记路径不复制大文件，移出时保留原文件不被删除。 |
| `2026-12-23` | `v1.2` | **全四模态「轮椅体验」正式发版（`v0.5.0`）**：<br>1. **生图一键组合包扩充至 14 套**：涵盖 `Z-Image-Turbo`（Q4/Q8）、`FLUX.2 Klein`（4B/9B）、`FLUX.1`（schnell / dev / Krea 写实 / Kontext）、`Juggernaut XL v9`、`Animagine XL 4.0`、`SDXL Turbo / Base`、`SD 1.5` 与 `Qwen-Image`（自动复用共享 VAE/编码器）；<br>2. **视频生成端到端打通（8 套 Wan 一键包）**：复用已装 31 MB `stable-diffusion.cpp`（`--vae-tiling --temporal-tiling --offload-to-cpu`），涵盖 `Wan 2.2 TI2V 5B`（Q3/Q4/Q6/Q8）、`Wan 2.1 1.3B` 与 `Wan 2.1 14B`（Q3/Q4/Q5），开放 `POST /v1/videos/generations` 网关与智能模态自动腾换显存；<br>3. **语音合成（TTS）+ 语音识别（ASR）端到端打通（15 套单包自包含）**：引入超轻纯 C++/ONNX `sherpa-onnx`（47 MB 一体化内核，零 PyTorch），涵盖 9 套 TTS（`Kokoro v1.1` 全量/Int8、`MeloTTS`、`VITS` 187/174/5 声线、`Piper` 中英女男声）与 6 套 ASR（`SenseVoice` Int8/全量、`Whisper Turbo/Small`、`Paraformer` 极速中文/普粤英三语），开放标准 OpenAI `POST /v1/audio/speech` 与 `POST /v1/audio/transcriptions`；<br>4. **分模态缺失内核自动提示、系统托盘 UI 线程修复 & 设置页排版加固**：修复 WinForms 托盘跨线程初始化与 GC 导致托盘不显示的问题；修复设置页内核下拉框撑破按钮排版问题；搜索出的非一键包仓库统一标示 `需自配包导入` + `详情`；<br>5. **试聊抽屉升级为四模态试玩窗（`对话 / 生图 / 视频 / 语音`）**：支持直接生成播放 WebM 视频、合成播放 WAV 语音以及上传音频文件转文字。 |
| `2026-12-23` | `v1.1` | **Phase 2 图像生成全链路接入（`v0.4.0`）**：引入轻量 `stable-diffusion.cpp`（`sd-server.exe`，Vulkan 仅 31 MB）自动装核器与独立进程管理；内置 4 套一键配套生图模型包（`Z-Image-Turbo`、`FLUX.1 schnell`、`SDXL Turbo`、`Qwen-Image`，自动配齐并复用 VAE/编码器，支持暂停/断点续传/取消）；落地真实「智能模态」显存腾换调度（显存不足自动暂下线 LLM 生图、下条对话惰性恢复）；网关开放标准 OpenAI `POST /v1/images/generations` 接口；「试聊」抽屉升级支持 `对话 / 生图` 双模式与图片内联预览保存；加固 GitHub 自动更新器（代理回退、UTF-8 中文路径及 15 秒重试替换脚本）。 |
| `2026-12-23` | `v1.0` | **品牌换装与 `v0.3.0` 体验全面打磨**：应用图标换为抠图蓝色 3D 等距圆角图标，默认外观主题升级为「淡蓝（`ice`）」并支持 6 套淡雅配色 + 自定义底色/强调色（冷启动原生背景同步零闪烁）；顶栏新增极简「试聊」抽屉（流式输出、思考过程折叠、实时 `tok/s`，用于快速验模）；关闭窗口默认最小化到 Windows 系统托盘（后台常驻网关，右键可停模/退出）；按模型独立记忆上下文长度并自动清理残留 `18080` 端口；下载管理支持「暂停 / 断点续传」与「取消」；全模态搜索支持下滑无限加载与 LLM 量化版本选择；设置页补齐原生目录浏览、打开目录与日志快捷入口。 |
| `2026-12-23` | `v0.9` | **正式定名 `LLM Studio` 并升级至 `v0.2.0`**：新增 PCL 式顶栏「下载管理」浮层（实时进度/速度/随时取消卡死任务与清理临时文件）；模型卡片补齐防误删垃圾箱图标；在线搜索改用显存适配 + 可信量化源智能排序；接入 GitHub Releases 自动更新检测与无损原地覆盖升级 + GitHub Actions 自动发版流（Buy Me a Coffee 入口延后至最终发布前补充）。 |
| `2026-12-23` | `v0.8` | **独立便携单文件整包（PyInstaller `--onefile`）+ `llama.cpp` 自动下载安装器**：新增冻结路径管理 [paths.py](file:///c:/Lennox/LLM_local/server/paths.py) 与硬件感知 `llama.cpp` 多镜像一键安装器 [runtime_installer.py](file:///c:/Lennox/LLM_local/server/runtime_installer.py)（支持 CUDA 13.5 / CUDA 12.4 / Vulkan / CPU 自动推荐、实时进度条、自动解压校验）；打包独立整包 `dist/LLM Station.exe`，发给他人免装环境双击即用。 |
| `2026-12-19` | `v0.7` | **初版可用桌面应用交付（v0.1）**：上下文改版为默认收起的 12 档细粒度胶囊滑条（支持 `1K–256K` 自定义）并启用 `-np 1` 适配 Claude Code 长系统提示词；Key 页极简化为前置复制图标 + 铅笔改名 + 垃圾箱删除；镜像源改用真实 HTTP 延迟测速；扩充至 12 款核验 GGUF 精选目录并接入实时在线搜索与镜像自动回退；打包原生无黑框桌面入口 `LLM Station.exe`（Edge WebView2 窗口）。 |
| `2026-12-19` | `v0.6` | Key 改名入口改为名称右侧极简铅笔图标（去掉文字按钮）；网关升级为高泛用多协议兼容层（同时支持 OpenAI Chat、Anthropic Messages/Claude Code、OpenAI Responses/Codex、`/v1/models/{id}`、多种鉴权头与自动路径归一化），确保接入 CC Switch 等任意工具仅填地址+模型名+Key 即可直连。 |
| `2026-12-19` | `v0.5` | 导航与界面进一步收敛：侧栏精简为 `模型` / `API Keys` / `用量统计` + 底部 `设置`；`模型` 页整合 `语言/语音/图像/视频` 子标签并在页顶放置「智能模态」与 `+`；`设置` 页统一收纳主题切换、可自定义下载路径、镜像源与硬件环境；清除全部多余废话标签（`未启用`、路由文案、调度说明胶囊、顶栏小字、语言页重复 Base URL）；明确 Harness 侧 LLM 管意图 + 工作站网关管无感显存调度的智能调用方案。 |
| `2026-12-19` | `v0.4` | UI 原型首轮精简定稿：移除顶栏冗余测速胶囊与控制栏无意义静态标签；统计页改名「用量统计」、Key 页改名「API Keys」；模型卡精简为仅留显存估算与 `tok/s`（预估→运行后替换真实均值）；Key 统一为工作站级、默认遮罩仅保留复制、去 `.env`/鉴权开关、留局域网开关；升级为显存感知的「智能模态」开关（显存够直接并行、不够才允许空间换时间）；各模态页补齐极简 `+` 下载入口。 |
| `2026-12-19` | `v0.3` | 定稿 Key 与 Base URL 方案：固定入口 `http://127.0.0.1:8787/v1`、固定展示模型名 `local` + 单活宽容路由（统计按真实模型记账）、`sk-local-` 前缀且允许本地随时复查复制、思考开关经网关动态注入 0 秒热生效。 |
| `2026-12-19` | `v0.2` | 明确项目内统一收纳管理（`data/` 自包含）；支持用 `uv` 统一管理环境，前期优先能跑通、暂不急着打包 `.exe`；UI 阶段可先接模拟网关（Mock Gateway）方便按指挥迭代；将「出 Key 与 Base URL 方案」标为待讨论项。 |
| `2026-12-19` | `v0.1` | 初始立项建档：确认路线 B、`llama.cpp` 底座、单活互斥、面向本地 Harness 的一键 Key/Base URL 网关、Claude 风格极简 UI、多模态“时间换空间”工作站调度、参考 `agy_token_shower` 的 Token 统计与 `tokens/s` 测速栏。 |
