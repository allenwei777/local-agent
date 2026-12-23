# 发票领域公开规则集样例

这是 `invoice` 领域包的公开合成参考规则集，不是真实业务规则或模型输出。

- 字段：发票号码、开票日期、购买方名称、销售方名称、金额、税额、税率、价税合计。
- 可执行规则：必填、`invoice_no`（8–20 位数字）、`date_iso`（有效 `YYYY-MM-DD` 日期）、数值范围，以及 `sum` 公式 `价税合计 = 金额 + 税额`（容差 0.01）。
- 暂不支持项：发票校验码、二维码与图片真伪校验记录为 `unsupported` 问题项。

使用示例：

```bash
cd backend && .venv/bin/python -m pytest tests/test_precheck_invoice.py -q
```

在当前运行环境中也可用 `PYTHONPATH=. python3 -m pytest tests/test_precheck_invoice.py -q`。

或在「材料预审 → 规则管理」选择材料类型「发票」，通过对话生成同类草稿并人工确认发布。规则集带 `domain: "invoice"`；旧规则集没有 `domain` 时仍按活动报名领域兼容处理。
