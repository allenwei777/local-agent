<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme-hero-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/readme-hero-light.svg" />
  <img src="docs/assets/readme-hero-light.svg" width="860" alt="local-agent — 本地优先的开源 RAG + Agent 工作台" />
</picture>

<p>
  <a href="https://github.com/allenwei777/local-agent/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/allenwei777/local-agent/ci.yml?branch=main&amp;label=CI&amp;style=flat-square&amp;labelColor=101010&amp;color=00d992" height="24" alt="CI" /></a>
  <a href="https://github.com/allenwei777/local-agent/releases/latest"><img src="https://img.shields.io/github/v/release/allenwei777/local-agent?include_prereleases&amp;label=release&amp;style=flat-square&amp;labelColor=101010&amp;color=00d992" height="24" alt="Latest release" /></a>
  <img src="docs/assets/badge-alpha.svg" height="24" alt="Developer Alpha" />
  <img src="docs/assets/badge-license.svg" height="24" alt="MIT License" />
  <img src="docs/assets/badge-local.svg" height="24" alt="Local-first" />
</p>

<p>
  <a href="#快速开始"><img src="docs/assets/readme-nav-quickstart.svg" height="28" alt="快速开始" /></a>&nbsp;
  <a href="#能力"><img src="docs/assets/readme-nav-features.svg" height="28" alt="能力" /></a>&nbsp;
  <a href="#架构"><img src="docs/assets/readme-nav-architecture.svg" height="28" alt="架构" /></a>&nbsp;
  <a href="#技术栈"><img src="docs/assets/readme-nav-stack.svg" height="28" alt="技术栈" /></a>&nbsp;
  <a href="https://allenwei777.github.io/local-agent/"><img src="docs/assets/readme-nav-website.svg" height="28" alt="官网" /></a>&nbsp;
  <a href="README.en.md"><img src="docs/assets/readme-nav-english.svg" height="28" alt="English" /></a>
</p>

<p><sub>聊天 · Markdown 知识库 · 带来源回答 · 受控工具执行 — 全部运行在自己的电脑上，运行时无需云 API。</sub></p>

</div>

> [!WARNING]
> **开发者 Alpha**：当前优先打磨本地聊天、资料知识库与可追溯引用。
> AI 终端、浏览器读取、材料预审与规则管理为实验功能；现有测试不等于所有自然语言命令可靠或安全。
> 核心发布门槛见 [Alpha→Beta 质量计划](docs/alpha-beta-quality.md)。

## 界面预览

<p align="center">
  <a href="https://allenwei777.github.io/local-agent/"><img src="docs/assets/preview-home.png" width="760" alt="local-agent 新对话首页：场景预设、自动路由与本地模型" /></a>
</p>

<p align="center"><sub>新对话首页：快速问答 / 文档问答 / 识图问答 / 代码助手 / 深度分析 / 计算工具<br />本地运行、自动判断资料检索与工具调用 · <a href="https://allenwei777.github.io/local-agent/">官网 ↗</a> · <a href="https://allenwei777.github.io/local-agent/stack.html">技术栈全链路 ↗</a></sub></p>

<p><sub><strong>01 · WHY</strong></sub></p>

## 为什么

- **本地优先**：聊天和知识库使用本地模型，无需云 API。没有遥测或贡献率采集。
- **可追溯**：回答附可回跳的来源；执行记录与模型解释分开。
- **单机开发者工具**：首版面向单人单机开发者，不是多租户企业生产服务。

<p><sub><strong>02 · CAPABILITIES</strong></sub></p>

## 能力

### 核心模块（可用）

| 模块 | 能力 |
| --- | --- |
| 对话 | 本地模型、流式回答（含思考过程）、停止生成、SQLite 会话恢复；识图模型可上传图片问答（PNG/JPEG/WebP，单张 ≤8MB，每条最多 6 张） |
| 知识库 | Markdown / TXT / JSON / JSONL / CSV / TSV / YAML / XML / HTML / 常见代码文件 / XLSX / DOCX / PPTX / PDF 上传（默认 32MB / 文件；页面支持多文件批量导入并按文件独立入库，`/api/documents/batch` 合并接口保留；PDF / Office 仅提取文本，无 OCR）、结构切片、断点续跑索引、搜索、重命名、重建索引、删除、原文与片段预览、引用回跳 |
| 引用问答 | LanceDB 向量 + SQLite FTS5 中文二元词召回，RRF 融合；引用随历史保存 |
| 自动路由 | 默认 `auto` 按确定性意图线索选择自由对话 / 知识库问答 / 只读工具；若初始落入自由对话、知识库有 ready 文档且无图片，会做一次本地语义探测（LanceDB cosine 距离 ≤ 0.45），命中切到知识库问答并附引用，无命中回退自由对话；不额外调用模型分类，API 可显式指定模式 |
| 项目记忆 | 项目边界、人工确认、版本替代、最多 6 条 / 次召回 |
| Agent | 知识搜索、文档读取、受控算术；执行事件持久化 |
| 任务中心 | 持久队列、取消、显式重试、重启恢复 |
| 体验 | 模型弹层（思考强度 / 输出上限 / 预设 / 采样参数）、问题目录、上下文用量、Markdown 导出、公式 / 表格 / 代码高亮、可拖拽调宽侧栏 |

### 实验功能

[模型服务](docs/chat-providers.md)支持硅基流动和自定义兼容地址。请使用自己的密钥。页面填写的 Key 默认只在当前进程有效。macOS 和 Windows 可选择保存到系统凭据库，重启时自动恢复。聊天默认使用 Ollama。在线对话默认只发送当前纯文本。可在同一服务内切换模型，并显式开启「携带本会话历史」延续最近问答。获取目录和发送固定短句 `Reply OK` 的连接测试均由用户主动发起。

| 模块 | 能力 |
| --- | --- |
| AI 终端 | 自然语言生成命令、副作用检查、`y` / `n` 确认、会话转录 |
| 浏览器读取 | 只读扩展、一次配对、后台重连、按站点授权 |
| 材料预审 | 规则集版本选择、多文件材料与文本块定位、四步任务流、双证据草稿、人工确认、取消/重试/归档/清理 |
| 规则管理 | 材料预审子模块：自然语言对话澄清、规则集草稿生成/修订、人工确认发布、冻结版本管理 |

<p><sub><strong>03 · QUICKSTART</strong></sub></p>

## 快速开始

前置：Python 3.11–3.14、Node 22（至少 22.12）或 24 LTS、官方 Ollama。
下载依赖和权重需要联网；安装后可离线使用本地聊天。

**1. 安装**

```bash
git clone https://github.com/allenwei777/local-agent.git
cd local-agent
cp .env.example .env
bash scripts/setup.sh
```

**2. 启动模型服务**

```bash
# 终端 1：仅本地、禁用云
bash scripts/ollama.sh serve
```

**3. 下载模型并启动工作台**

```bash
# 终端 2：首次联网下载，已有则跳过
bash scripts/ollama.sh pull qwen3:14b
bash scripts/ollama.sh pull bge-m3
bash scripts/start.sh
```

打开 **http://127.0.0.1:8000/**。默认模型来自 `.env`（示例为 `qwen3:14b`）；工作模式默认自动判断（普通对话 / 资料检索 / 只读工具），模型选择弹层可切换模型并调整思考强度与输出上限。识图问答需切换到标注「识图」的已安装本地模型。

第一次体验：

1. 导入 `examples/sample-knowledge.md`，直接问“这份文档的设计原则是什么”，自动进入知识库问答并展示引用。
2. 直接要求“帮我计算 (73*4)+8/2”，自动进入 Agent 工具，展开执行记录观察调用过程。
3. 到「材料预审 · 实验」进入「规则管理」，用自然语言描述预审需求并确认发布规则集；回到「材料预审」上传材料即可预审。

> 聊天/任务中心的工具只读；需要 shell 时使用单独确认的 AI 终端。

<p><sub><strong>04 · ARCHITECTURE</strong></sub></p>

## 架构

| 层 | 实现 |
| --- | --- |
| Web | React / TypeScript / Vite / Ant Design |
| API | FastAPI / Pydantic / HTTPX |
| 推理 | 本地 Ollama 聊天与嵌入；模型能力（识图/工具/思考）取自本机模型声明 |
| 文档解析 | 本地文本提取：文本/代码/结构化文件、XLSX/DOCX/PPTX/PDF（仅文本，无 OCR） |
| 业务数据 | SQLite：会话、图片元数据、文档、片段、任务队列、运行事件、项目与记忆；材料预审、规则管理、材料与规则集版本使用独立 SQLite 文件 |
| 检索副本 | LanceDB dense vectors + SQLite FTS5 |

<p><sub><strong>05 · TECH STACK</strong></sub></p>

## 技术栈

| 层 | 选型 |
| --- | --- |
| 推理模型 | Qwen4-35B-A3B（MoE，35B 总参数 / 每 token 激活约 3B，原生多模态与四档思考）；NVFP4 量化约 35GB 磁盘、23.6GB 显存；轻量备选 `qwen3:14b` |
| 本地推理 | Ollama 0.40.25 + Apple MLX/Metal，100% GPU 卸载；xgrammar 结构化输出 / 工具调用；128K 上下文、KV cache `q8_0`、流式 PLE、MTP 投机解码 |
| 嵌入与检索 | `bge-m3` 嵌入 + LanceDB 向量 + SQLite FTS5 中文二元词，RRF 融合 |
| 后端 | Python FastAPI + Uvicorn（127.0.0.1:8000），SSE 推送 meta / thinking / token / citation / done |
| 前端 | React 18 + TypeScript + Vite + Ant Design |
| 数据与存储 | SQLite（会话、图片元数据、文档、任务、记忆、运行事件）与本地 `data/` 文件；预审、规则管理与规则集版本使用独立 SQLite |
| 部署安全 | 仅监听 127.0.0.1、禁用云、启动前体检（端口 + 内存）、看门狗（内存 / swap / 模型体积 / LLM 数量）、AI 终端人工确认无沙箱 |

完整链路（模型结构、量化、MLX、流式 PLE、MTP、看门狗脚本与本机实测）见
[官网技术栈页](https://allenwei777.github.io/local-agent/stack.html)。上述守护脚本为本机参考配置，不在仓库内分发。

<p><sub><strong>06 · DEEP DIVE</strong></sub></p>

## 深入

<details>
<summary><strong>对话、自动路由与生成参数</strong> · 自动选模式、识图上传、设置记忆</summary>

新对话默认使用 `auto` 工作模式：后端先按确定性意图线索把每轮请求路由到自由对话、知识库问答或只读 Agent 工具，不额外调用模型分类；显式传入 `mode` 时按指定模式执行，当前判断显示在右侧摘要中。若初始路由是自由对话、知识库存在 ready 文档且消息没有图片，后端会先用本地 `bge-m3` + LanceDB 做一次语义探测，只保留 cosine 距离 ≤ 0.45 的片段，再与 FTS5 结果做 RRF 融合：有相关证据则切到知识库问答并附引用，无证据自动回退自由对话；选用的引用会随消息保存并发送 `citation` 事件。阈值是按当前 `bge-m3` 与本地样本校准的经验值，更换嵌入模型后需要重新校准（详见 [知识库方案 · 自动模式知识库探测](docs/knowledge-design.md#自动模式知识库探测)）。

模型选择弹层可切换本机已安装模型、设置思考强度（关闭/低/高/极高）、输出上限与预设场景，并展开高级采样参数；设置保存在浏览器 `localStorage`。带思考能力的模型会流式显示思考过程。

标注「识图」的模型可在输入区上传 PNG/JPEG/WebP 图片（单张 ≤8MB，每条最多 6 张），图片保存在本机 `data/images`，不写入知识库。文档附件同样从输入区上传，仅作用于当前会话的知识检索。

</details>

<details>
<summary><strong>项目与长期记忆</strong> · 项目边界、人工确认、版本替代</summary>

导航「项目记忆」管理项目与长期记忆。项目同时作为新对话的记忆边界：
在项目记忆页选中项目后，新开对话会绑定该项目，已有会话不能在原会话上切换项目。

记忆分为个人偏好、项目规则、已确认决策、当前进度与会话摘要。手动保存的记录直接生效，
模型提取的候选必须人工确认，未确认的候选不参与召回。对话时只召回与当前问题匹配、
未过期的生效记忆，最多 6 条，并受上下文预算约束。

同主题修改会生成新版本并替代旧版；删除项目会解绑会话但保留原始会话。
记忆不是执行证据或操作授权；每条约 800 字节。

</details>

<details>
<summary><strong>材料预审与规则管理（实验）</strong> · 对话生成规则、冻结版本、双证据确认</summary>

导航「材料预审 · 实验」分为两个子模块：

- **规则管理**：先选择材料类型（当前内置「活动报名材料」与「发票」），再用自然语言描述检查字段、必填/选填、格式/长度/范围、公式、例外和暂不支持项；AI 通过对话澄清并生成规则集草稿，草稿可表格或 JSON 修订，结构校验通过后由人勾选确认，发布为只追加、不可覆盖的规则集版本。
- **材料预审**：选择已冻结的规则集版本，上传多文件材料（最多 5 个文件，单文件提取上限 48000 字；上下文不足时自动下调上限），执行 **查询规则与材料 → 抽取事实 → 校验引用 → 生成草稿**。草稿逐字段展示填写值、状态、规则编号/规则原文行号与材料引用行号；依据不全、无依据、规则冲突或待确认会阻止确认，确认前必须勾选“我已核对材料和规则原文”。

领域包决定可用字段、场景/人群和规则类型：活动报名包支持申请人姓名、联系人邮箱、手机号、年龄及校园/社区/讲座、学生/工作人员；发票包支持发票号码、开票日期、购买方/销售方名称、金额、税额、税率、价税合计，`invoice_no`/`date_iso` 格式、数值范围和 `sum` 公式（如价税合计 = 金额 + 税额，容差校验）。图片分辨率、二维码/OCR、附件检查和发票真伪仍记录为问题项。任务、材料、规则集、规则生成草稿分别使用独立 SQLite（`precheck-reviews.db`、`precheck-materials.db`、`precheck-rules.db`、`precheck-rule-authoring.db`）；任务列表支持搜索、状态筛选、取消、重试、归档和过期清理。

> 材料预审与规则管理仍是实验能力；AI 只生成规则草稿，未人工确认发布不会进入材料预审，确认只记录本机核对结果，不代表报名或业务审批通过。

</details>

<details>
<summary><strong>浏览器读取（可选扩展 · 实验）</strong> · 只读、一次配对、后台重连</summary>

手动在 Chrome 配置中安装[只读扩展](browser-extension/README.md)，配对本地服务，
按站点授权后新 Tab 读取可见正文和控件；可显式交给本机模型分析。

首次配对一次，之后后台自动连接、日常只输入网址，不用一直开控制页。
配对身份仅 Origin/令牌散列持久化；正文和分析只内存保存。
当前扩展为 0.2；从 0.1 升级需重新加载扩展并完成一次配对迁移。

无点击、提交、请求头、Cookie/浏览器存储读取。网页访问会联网，
内容临时在内存约 10 分钟，不写数据库。真实登录复用尚需安装后验收。

</details>

<details>
<summary><strong>后台任务中心</strong> · 持久队列、取消、重试</summary>

打开导航中的「任务中心」，输入指令并提交。任务立即持久化到本机数据库，
由独立后台 worker 执行；刷新、换页或关闭网页不会取消任务。

可取消排队/执行中的任务；失败、取消或中断后可显式创建重试任务，旧记录保留。
服务重启继续排队任务，执行中任务标记中断，不自动重放。

例如输入“查询 8091 端口被哪个进程监听”，**先勾选允许只读本机诊断**。
诊断仅开放 TCP 监听进程与系统基本信息，不开放任意命令、结束进程或桌面控制。

</details>

<details>
<summary><strong>AI 终端（实验）</strong> · 生成命令、人工确认、无沙箱</summary>

打开「AI 终端」使用与对话页统一的单侧栏、中央内容、右摘要外壳；主区保留等宽命令/输出观感。
底部固定一个 `❯` 自然语言输入框，右侧目录仅导航当前已加载的最近任务。

自然语言输入 → AI 生成实际命令/参数或完整 shell 脚本 → 后端检查计划与副作用 →
观察类且未检测到写入等副作用的查询自动执行；其他计划展示影响，
输入 `y` 执行、`n` 取消（也可点内联按钮）→ 后台执行 → stdout/stderr、退出码和解释追加。

`y` 一次代表：允许以当前账号运行、接受无 OS 沙箱、接受屏幕上列出的文件修改/网络影响。
确认绑定这份完整命令（hash），10 分钟有效；内容变化需重新生成。取消只停止进程，不回滚文件修改。

> **没有 OS 沙箱或网络防火墙。** 初始 cwd 限制在配置工作区，但命令可以访问当前账号能访问的文件和网络。
> 运行时推理本地，确认的命令可能联网，与模型禁云是不同边界。不要对不可信项目/脚本提供授权。

默认工作区为本仓库，可通过本机 `.env` 的 `TERMINAL_WORKSPACE` 改为另一可信项目。
详见[终端窗口方案](docs/terminal-console-design.md)与[生成式终端方案](docs/generative-terminal-design.md)。

</details>

<p><sub><strong>07 · VERIFY</strong></sub></p>

## 验证

```bash
cd backend
.venv/bin/python -m pytest -q
.venv/bin/ruff check app tests
cd ../frontend
npm test
npm run build
cd ../browser-extension
npm test
cd ..
backend/.venv/bin/ruff check --config backend/pyproject.toml scripts
```

真实本地测试另有 `scripts/smoke-local.py`，不能把 mock 测试当成真实推理。
仓库源检查：`python scripts/check-public.py`，只是辅助检查，不是完整秘密扫描。

<p><sub><strong>08 · BOUNDARIES</strong></sub></p>

## 边界

- 首版不支持 OCR/扫描件识别、联网搜索、企业连接器、多人登录，不宣称十几万字能一次性装进上下文。PDF/DOCX/PPTX/XLSX 只提取文本，不解析内嵌图片或图表；图片问答依赖标注「识图」的本地模型。
- 长文档批次 1 已实现 32MB 导入、分页预览、会话范围检索与断点续跑；分层摘要与全书问答尚未实现。
- Agent 工具只读；AI 终端人工确认后可执行命令、访问当前账号的文件和网络，没有 OS 沙箱。
- 材料预审仍是实验工作流：AI 只生成规则草稿和事实抽取结果，规则必须人工确认后发布，材料预审不验证证件真假，也不支持图片分辨率或 OCR。
- 项目记忆只召回已生效且在预算内的条目；图片附件与模型输出不作为知识库证据。
- 单后端 worker，无企业认证/审计/高可用，不对公网开放；物理断网、长期压力与完整安全审计未认证。

<p><sub><strong>09 · DOCS</strong></sub></p>

## 文档

| 文档 | 内容 | 类型 |
| --- | --- | --- |
| [总方案](docs/product-plan.md) | 产品定位、交付边界与模块顺序 | 设计 |
| [知识库](docs/knowledge-design.md) | 导入、切片、混合检索、自动模式探测与引用 | 设计 |
| [超长文档](docs/long-document-design.md) | 32MB 导入、分页、会话检索；摘要与全书问答未实现 | 设计 |
| [Agent](docs/agent-design.md) | 工具注册、循环、预算与事件 | 设计 |
| [浏览器读取](docs/browser-reader-implementation.md) | 扩展配对、读取边界与验收 | 实现 / 验收 |
| [后台任务](docs/background-jobs-design.md) | 队列、worker、取消与重试 | 设计 |
| [终端窗口](docs/terminal-console-design.md) / [生成式终端](docs/generative-terminal-design.md) | 会话终端与命令生成 | 设计 |
| [启动/配置](docs/setup.md) | 环境、模型、数据与端口 | 指南 |
| [验收记录](docs/product-acceptance.md) | 自动测试、真实推理、浏览器验收 | 验收 |

更多入口：[文档导航](docs/README.md)、[演进历史](docs/evolution.md)、[问题与决策记录](docs/problem-log.md)。

<p><sub><strong>10 · OPEN SOURCE</strong></sub></p>

## 开源

源码 [MIT](LICENSE)，模型许可见 [models.md](docs/models.md)，依赖许可见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。权重、私有资料、`.env`、运行数据库和缓存不提交。
贡献规则见 [CONTRIBUTING.md](CONTRIBUTING.md)。


---

<div align="center">
  <sub><strong>local-agent</strong> · MIT License · Developer Alpha · Local-first</sub><br />
  <sub><a href="https://allenwei777.github.io/local-agent/">官网</a> · <a href="https://allenwei777.github.io/local-agent/stack.html">技术栈全链路</a> · <a href="README.en.md">English</a> · <a href="README.html">HTML 阅读版</a> · <a href="CONTRIBUTING.md">贡献指南</a> · <a href="THIRD_PARTY_NOTICES.md">第三方许可</a></sub>
</div>
