# 干净环境验收与发布检查清单

本页记录可复跑的验收步骤、2026-12-23 的实测证据和发布边界。它补上了
[Alpha→Beta 质量计划](alpha-beta-quality.md)中“干净环境安装”和“文档/发布”两项门槛；
没有把 Alpha 预发布写成 Beta 或稳定版认证。

## 1. 干净环境验收

### 环境与方法

- 从公开远端全新克隆：`https://github.com/allenwei777/local-agent.git`，验收提交
  `41d217d`（`docs: sync project documentation with current implementation`）。
- 临时目录 `/tmp/local-agent-clean`；克隆后不存在 `.env`、`data/`、数据库、
  `backend/.venv` 或 `node_modules`。
- 主机为 macOS，系统 `Python 3.14.7`、Node `v22.23.2`；复用本机已安装的 Ollama
  `0.40.25` 服务（`127.0.0.1:11434`）。**边界：没有在全新机器上重装 Ollama，也没有
  重新下载数 GB 模型权重；模型准备命令验证的是已有权重可复用。**
- 没有物理断网；没有做长期压测或独立安全审计。

### 执行步骤与结果

```bash
git clone --depth 1 https://github.com/allenwei777/local-agent.git /tmp/local-agent-clean
cd /tmp/local-agent-clean
cp .env.example .env
bash scripts/setup.sh
bash scripts/ollama.sh pull qwen3:14b
bash scripts/ollama.sh pull bge-m3
BACKEND_PORT=8100 bash scripts/start.sh
```

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 干净依赖安装 | `bash scripts/setup.sh` | 通过，约 1 分 39 秒；新建 `backend/.venv`，从公共 PyPI/npm 安装并完成前端构建 |
| 模型准备 | `bash scripts/ollama.sh pull qwen3:14b`、`bash scripts/ollama.sh pull bge-m3` | 两条命令均 `success`；复用已有本地权重 |
| 后端测试 | `backend/.venv/bin/python -m pytest -q` | `275 passed, 1 warning`（Starlette/httpx 弃用提示），19.30 秒 |
| 后端静态检查 | `backend/.venv/bin/python -m ruff check app tests` | 通过 |
| 公开源码检查 | `python3 scripts/check-public.py` | `Public-source guard: passed` |
| 前端测试 | `npm test -- --run` | 6 个测试文件、27 个用例通过 |
| 浏览器扩展逻辑测试 | `cd browser-extension && npm test` | 12 个用例通过 |
| 前端构建 | `bash scripts/setup.sh` 内 `npm run build` | 通过；保留大 chunk 体积警告，不是错误 |
| 启动与页面 | `BACKEND_PORT=8100 bash scripts/start.sh` | `/`、`/documents`、构建后的 JS 资源均返回 `200` |
| 模型接口 | `GET /api/models` | `status=ready`，列出 `qwen4:35b-a3b-nvfp4`、`qwen3:14b` |
| 示例资料导入 | `POST /api/documents` 上传 `examples/sample-knowledge.md` | `pending → indexing 0/6 → ready 6/6` |
| 第一次知识问答 | `POST /api/chats/stream`，`mode=auto`、`reasoning_effort=off`，问题“这份文档的设计原则是什么？” | SSE `meta.mode=knowledge`、`model=qwen3:14b`；4 条 citation；回答带 `[1]` 且正确说明“本地优先 / 带出处的回答”；收到 `done` |

验收后已停止 8100 的临时实例并删除 `/tmp/local-agent-clean`。运行产生的 `data/`
被 `.gitignore` 忽略，干净克隆在测试和运行后 `git status --short` 保持为空。

### 复跑口径

上述测试只证明新源码克隆、新虚拟环境、新 `node_modules`、空数据库和独立端口上的
首次体验路径可走通；不要据此宣称任意模型下载速度、跨平台硬件适配或长期稳定性。
模型准备命令如果在本机已有权重会很快成功，全新机器仍需要网络下载模型权重。

## 2. 第一版发布检查

检查日期：2026-12-23；目标发布：`v0.1.0-alpha.2`（Developer Alpha Pre-release）。

| 类别 | 检查内容 | 结论 |
| --- | --- | --- |
| 仓库元数据 | 公开仓库；描述、官网 `https://allenwei777.github.io/local-agent/`、topics 已设置；默认分支 `main` | 通过 |
| 许可证 | `LICENSE` 为 MIT；`THIRD_PARTY_NOTICES.md` 列出直接依赖许可；模型权重不随仓库分发 | 通过（摘要不是完整法律审计） |
| 忽略规则 | `.gitignore` 忽略 `.env`、`data/`、数据库、LanceDB、`.venv`、`node_modules`、前端构建产物、本机验收产物 | 通过；干净克隆确认不含这些文件 |
| 公共源码守卫 | `python3 scripts/check-public.py` 在干净克隆通过；两张预览 PNG 仍标记为人工复核项 | 通过 |
| CI | 最近 5 次 `main` 推送的 CI 均为 `success`，包含 `guard`、`backend (3.11/3.12/3.14)`、`frontend` | 通过 |
| 分支保护 | required checks 为上述 5 项且 `strict=true`；禁止 force push 和分支删除；未强制要求管理员 | 通过（管理员可绕过） |
| Release 工作流 | `.github/workflows/release.yml` 由 `v*` 标签触发；带 `-` 的标签自动标记 Pre-release；优先读取 `CHANGELOG.md` 对应版本段，找不到时回退 GitHub 自动生成说明，并附 Full Changelog 链接 | 通过；本地已验证本版 CHANGELOG 提取结果 |
| 版本一致性 | `frontend/package.json`、`frontend/package-lock.json`、FastAPI 应用版本、官网公告版本、CHANGELOG 均为 `v0.1.0-alpha.2` / `0.1.0-alpha.2`；浏览器扩展独立为 `0.2.0` 并在清单中说明 | 通过 |
| 发布说明 | `CHANGELOG.md` 中 `[0.1.0-alpha.2]` 段包含本轮验证、发布检查以及 Alpha.1 之后的功能/界面/文档变更 | 通过 |
| 历史预发布 | `v0.1.0-alpha.1` 已存在且为 Pre-release，指向历史提交 `cdcc550`；本版在其后新增更改上发布 | 通过 |
| 已知边界 | 失败恢复广覆盖门槛、运行/重启与端口冲突诊断门槛仍未勾选；不做 Beta/稳定版声明；大 chunk 与 httpx 弃用提示作为非阻塞已知项记录 | 保留为 Alpha 边界 |

### 发布判定

- **可以发布 `v0.1.0-alpha.2` 预发布**：源码、依赖安装、测试、首次知识问答、许可证/公开内容、
  CI/分支保护、版本号与发布说明均通过检查。
- **不能标记为 Beta 或稳定版**：`alpha-beta-quality.md` 中失败恢复广覆盖和运行/安装诊断
  仍有未验收项；物理断网、长期压力、跨平台完整矩阵和完整安全/许可证审计也未做。


## 3. 在线模型功能发布准备

以下条目适用于当前工作树中的在线纯文本功能。[第 5 批验收记录](chat-providers.md#第-5-批验收)

- [x] 在后端测试进程只可连接本机 Ollama 的条件下跑通本地聊天、嵌入和带引用的知识库问答。
- [x] 用模拟网关和合成数据核对配置、模型发现、连接测试、在线流式对话与发出的字段。
- [x] 完成后端、前端和扩展测试，检查生产构建、Ruff 与公开源码。
- [x] 维护者手动通过硅基流动的基础在线纯文本验收。
- [x] 两个模拟网关通过会话内换模型、历史授权与关闭、跨服务重新确认的验收。原有暂存区已核对，包含独立的终端等改动，发布时需分别选取。
- [ ] 真实自定义网关在可用后补测。当前覆盖的是模拟互操作。
- [ ] 确定待发布版本与提交范围，在对应提交上跑远端 CI 并人工复核公开内容，再按版本流程打标签。

当前状态是本机、模拟和硅基流动基础路径已验收。版本号、标签和 GitHub 发布待确定。
