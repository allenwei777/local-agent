# 文档导航与维护约定

local-agent 是单人单机、本地优先的 RAG + Agent 工作台。项目希望把模型回答、证据检索和真实工具执行放在同一个可检查的界面中，而不是把模型说“做过了”当成执行成功。源码 MIT；模型与依赖保留各自许可。安装可以联网，模型推理在本机；经确认的终端命令仍可能联网，两者不是同一边界。

## 推荐阅读顺序

1. [项目 README](../README.md)：产品范围与快速开始。
2. [架构](architecture.md)：当前运行路径、存储职责和安全边界。
3. [演进历史](evolution.md)：为什么增加这些模块、哪些方案被替换。
4. [问题与决策记录](problem-log.md)：现象、原因、处理、验证和剩余风险。
5. [推理可靠性实验](reasoning-reliability.md)：失败实验、精确校验与评测局限。
6. [验收记录](product-acceptance.md)：自动测试、真实推理、浏览器验收分开记录。
7. [路线图](roadmap.md)、[贡献指南](../CONTRIBUTING.md)：未完成项和协作规则。

## 最新质量证据

[干净环境验收与发布检查清单](release-checklist.md)、[质量闭环报告](quality-acceptance-report.md)、[人工评分结果](evaluation-adjudicated.json)、[核心API验收](core-acceptance-results.json)、[终端API验收](terminal-acceptance-results.json)、[重启验收](restart-acceptance-results.json)。复跑脚本在scripts/acceptance-*与scripts/eval-product.py；干净环境验收与这些隔离数据验收分开记录。

## 专题设计

- [Aim 2 Step 1 复跑入口](../examples/rule-contract/README.md)：规则结构、四组参考样例、反例与证据边界。
- [Aim 2 规则化七步](aim2/README.md)：契约、基线、修订确认、版本执行、页面、变更恢复、封存验收；含证据文件与复跑命令。

- [总方案](product-plan.md)、[知识库](knowledge-design.md)（含自动模式探测）、[Agent](agent-design.md)、[架构](architecture.md)。
- [超长文档分层摘要与全书问答](long-document-design.md)（批次1已实现：32MB 导入、分段分页、会话范围检索与断点续跑；分层摘要与全书问答未实现）。
- [工作台](workbench-design.md)、[内容渲染](rendering-design.md)。
- [浏览器读取实现与验收](browser-reader-implementation.md)、[扩展安装](../browser-extension/README.md)。
- [后台任务](background-jobs-design.md)。
- [早期固定目录终端](ai-terminal-design.md)、[生成式终端](generative-terminal-design.md)、[会话终端](terminal-console-design.md)。
- [安装](setup.md)、[本地运行](local-runtime-design.md)、[模型](models.md)、[干净环境验收与发布检查](release-checklist.md)。

早期设计和验收段落保留为历史证据，不代表当前能力。阅读时先看文件顶部“当前状态”及架构页；提交存在不等于已发布版本，也不等于运行中的服务已加载更新。

## 每次改动必须留下什么

- 问题：可公开复现的现象、预期与实际、影响范围。
- 决策：根因证据、考虑过的方案、为何采用或放弃。
- 实现：模块路径、关联提交、兼容与迁移影响。
- 验证：测试类型、环境/模型/参数、实际结论，失败也保留。
- 边界：仍未解决、未验证和可能退化的情况。
- 文档同步：README 能力、架构、专题设计、问题记录、CHANGELOG；路线图只标记真实完成项。

不提交真实数据库、模型权重、私有资料、机器账号路径、凭据、原始隐藏思考或抓取缓存。示例用公开/合成数据。不要把一台机器、一组题、一次截图写成普遍性能或安全保证。

## 本次审计发现

文档覆盖了早期聊天、RAG、Agent、后台任务和生成式终端，但最新单侧栏、问题导航、上下文、菜单及推理实验未同步。README 的搜索入口、macOS 独立窗口描述和架构的“所有计划都确认”已过时；部分历史文档未标清版本。此轮补齐导航、演进、问题记录与推理实验，更新主要入口。没有将历史实测冒充当前重测，也没有完成外部安全/许可证审计。
