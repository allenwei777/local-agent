# Aim 3 Step 1：规则集与材料证据契约

本目录是**公开合成参考样例**，不是真实业务规则、模型输出或封存验收集。姓名、邮箱、手机号、年龄与文件内容均为自制素材。

## 做了什么

- `backend/app/precheck_contract.py`：纯 Python 标准库校验，定义带版本规则集、`required/optional/format/length/range` 规则、原文对账、材料文件、事实证据和预期状态的结构契约。
- `scripts/check-precheck-contract.py`：离线运行参考规则集与 6 条参考材料，检查 10 类反例、快照变化与结构/语义隔离。
- `backend/tests/test_precheck_contract.py`：覆盖规则/材料结构、约束、例外、证据定位、未知引用和 CLI 退出码。

## 怎么验证

在仓库根目录执行（不需要 Ollama、工作台或数据库）：

```bash
python3 scripts/check-precheck-contract.py
cd backend
.venv/bin/python -m pytest tests/test_precheck_contract.py -q
```

预期：规则集 `contract_valid=true`（9 条规则、2 个问题、11 段对账），6 条参考材料 `contract_valid=true`，10 类反例全部被拒绝。

`--input` 可校验单个 `{rule_set, materials}` JSON 对象；结构错误退出 2 并返回 `code/path/message`。

## 边界

本步只验证规则集和材料案例的结构、引用与证据行范围。它不调用模型抽取材料、不执行规则判定，也不作人工确认。`semantic_outcome_control` 把缺项预期改成齐全后结构仍合法，这是为了证明结构检查不能替代语义核验和后续执行引擎。
