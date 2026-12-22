# Aim 2：PRD 规则化

Aim 2 的目标是把 PRD 拆成可验证的规则、由开发者确认，再让 AI 按规则写代码，最终让代码与 PRD 明确写下的规则一致。本目录记录其中**规则生产与确认**这半段（Step 1–7），代码生成不在本阶段范围内。

步骤设计说明暂未随本仓库发布；本目录保留可复跑的脚本与证据。

## 七步与入口

| 步骤 | 做了什么 | 文档 |
| --- | --- | --- |
| Step 1 | 规则契约：字段/范围/要求/例外/依据五元组、结构校验、参考样例 | 未随仓库发布 |
| Step 2 | 本机模型提取基线，v1 与 v2 两版提示词对比 | 未随仓库发布 |
| Step 3 | 人工修订与确认：基于最新修订、摘要比对、版本追加 | 未随仓库发布 |
| Step 4 | 确认版本执行：编译规则表、六种字段状态、三种整体结论 | 未随仓库发布 |
| Step 5 | 规则工作台页面：三栏平铺、修订、确认、执行记录 | 未随仓库发布 |
| Step 6 | 原文变更与中断恢复：追加新修订、旧版本可执行、失败不续跑 | 未随仓库发布 |
| Step 7 | 封存验收：真实服务 + 真实模型的 18 项断言 | 未随仓库发布 |
| 总结 | 目标、七步交付、关键结论、边界与下一步 | 未随仓库发布 |

## 证据文件

- `step2-baseline-v1.json`、`step2-baseline-v2.json`：6 个样例的模型原始输出、结构校验结果、对账规范化记录与评分。
- `step7-acceptance.json`：18 项断言的名称、期望、实际与耗时，`ok` 字段为整体结论。
- `screenshots/`：内置浏览器验收截图（草稿表格、确认与执行面板、列宽修复前对照）。

## 复跑

```bash
bash scripts/start.sh &
backend/.venv/bin/python scripts/eval-rule-extraction.py --limit 6 --prompt v2
backend/.venv/bin/python scripts/acceptance-rule-studio.py
cd backend && .venv/bin/python -m pytest tests/test_rule_studio.py tests/test_rule_studio_api.py -q
cd ../frontend && npm run build
```

## 边界

- 只覆盖申请人姓名与联系人邮箱两个字段的必填性，范围 all/student/staff，允许一层例外。
- 只判断材料“填没填”，不校验格式、长度、真实性；执行结论不是审核结论。
- 6 个样例由提示词作者编写、其中 4 个已公开，不能当作泛化准确率。
- 单机单进程、无身份签名，确认记录不追溯到自然人。
- `rule-studio.db` 独立于业务库，清理它只会丢历史修订与执行记录。
