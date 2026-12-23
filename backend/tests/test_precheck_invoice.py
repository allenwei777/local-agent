"""Domain-pack and invoice-precheck validation tests."""

import asyncio
import copy
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.precheck_contract import ContractError, check_rule_set
from app.precheck_domains import get_domain
from app.precheck_engine import evaluate_rule_set, parse_fact_output
from app.precheck_material_service import PrecheckMaterialService, build_blocks
from app.precheck_review_service import PrecheckReviewService
from app.precheck_rule_authoring import draft_digest
from app.precheck_rule_authoring_service import PrecheckRuleAuthoringService
from app.precheck_rule_service import PrecheckRuleSetService
from app.routes.precheck_rule_authoring import make_router
from app.routes.precheck_rule_sets import make_router as make_rule_sets_router
from app.store.precheck_materials import PrecheckMaterialRepository
from app.store.precheck_reviews import PrecheckReviewRepository
from app.store.precheck_rule_authoring import RuleAuthoringRepository
from app.store.precheck_rules import PrecheckRuleSetRepository

ROOT = Path(__file__).resolve().parents[2]
INVOICE_RULE_SET = json.loads(
    (ROOT / "examples" / "precheck-invoice" / "rule-set.json").read_text(encoding="utf-8")
)
INVOICE_PACK = get_domain("invoice")

INVOICE_TEXT = "\n".join([
    "发票号码：12345678",
    "开票日期：2026-12-20",
    "购买方名称：甲公司",
    "销售方名称：乙公司",
    "金额：100.00",
    "税额：13.00",
    "税率：13",
    "价税合计：113.00",
])


def invoice_material(text: str) -> dict:
    blocks = build_blocks("F1", text)
    return {
        "material_id": "a" * 32,
        "fingerprint_sha256": "b" * 64,
        "files": [{"file_id": "F1", "name": "invoice.txt", "text": text, "blocks": blocks}],
        "blocks": blocks,
        "total_chars": len(text),
    }


def fact(field, value, quote):
    return {
        "field": field, "present": True, "value": value,
        "evidence": [{"block_id": "F1:B1", "quote": quote}],
    }


def invoice_facts(total="113.00", *, invoice_no="12345678", invoice_date="2026-12-20"):
    lines = {
        "发票号码": invoice_no,
        "开票日期": invoice_date,
        "购买方名称": "甲公司",
        "销售方名称": "乙公司",
        "金额": "100.00",
        "税额": "13.00",
        "税率": "13",
        "价税合计": total,
    }
    return [
        fact(field, value, f"{field}：{value}") for field, value in lines.items()
    ]


def test_invoice_rule_set_contract_and_domain_isolation():
    result = check_rule_set(INVOICE_RULE_SET)
    assert result["contract_valid"] is True
    assert result["domain"] == "invoice"
    assert result["rules"] == 14 and result["issues"] == 1
    assert INVOICE_PACK.events == {"all": "全部"}

    wrong_domain = copy.deepcopy(INVOICE_RULE_SET)
    wrong_domain["domain"] = "activity_registration"
    with pytest.raises(ContractError) as exc:
        check_rule_set(wrong_domain)
    assert exc.value.code == "unsupported_value" and exc.value.path.endswith(".field")

    bad_formula = copy.deepcopy(INVOICE_RULE_SET)
    bad_formula["rules"][-1]["constraint"]["right"] = ["购买方名称", "税额"]
    with pytest.raises(ContractError) as exc:
        check_rule_set(bad_formula)
    assert exc.value.path.endswith(".constraint")


def test_parse_and_evaluate_invoice_facts_with_formula():
    raw = json.dumps({"facts": invoice_facts()}, ensure_ascii=False)
    parsed = parse_fact_output(raw, invoice_material(INVOICE_TEXT), INVOICE_PACK)
    assert [row["field"] for row in parsed] == list(INVOICE_PACK.fields)

    evaluation = evaluate_rule_set(INVOICE_RULE_SET, "all", "all", parsed)
    by_field = {row["field"]: row for row in evaluation["items"]}
    assert all(row["statuses"] == ["齐全"] for row in by_field.values())
    assert evaluation["blocking"] == []

    wrong = invoice_facts(total="130.00")
    wrong_material = invoice_material(INVOICE_TEXT.replace("价税合计：113.00", "价税合计：130.00"))
    wrong_raw = json.dumps({"facts": wrong}, ensure_ascii=False)
    wrong_parsed = parse_fact_output(wrong_raw, wrong_material, INVOICE_PACK)
    wrong_eval = evaluate_rule_set(INVOICE_RULE_SET, "all", "all", wrong_parsed)
    wrong_by_field = {row["field"]: row for row in wrong_eval["items"]}
    assert wrong_by_field["价税合计"]["statuses"] == ["计算错误"]
    assert "计算错误" not in wrong_eval["blocking"]


def test_invoice_formats_and_ranges_are_enforced():
    facts = invoice_facts(invoice_no="123", invoice_date="2026-02-30")
    for row in facts:
        if row["field"] == "金额":
            row["value"] = "-1"
        if row["field"] == "税率":
            row["value"] = "130"
    evaluation = evaluate_rule_set(INVOICE_RULE_SET, "all", "all", facts)
    by_field = {row["field"]: row for row in evaluation["items"]}
    assert by_field["发票号码"]["statuses"] == ["格式错误"]
    assert by_field["开票日期"]["statuses"] == ["格式错误"]
    assert by_field["金额"]["statuses"] == ["超出范围"]
    assert by_field["税率"]["statuses"] == ["超出范围"]


def test_invoice_review_service_passes_domain_pack_to_extractor(tmp_path):
    settings = Settings(_env_file=None, db_path=tmp_path / "studio.db", data_dir=tmp_path,
                        lancedb_dir=tmp_path / "lancedb")
    rule_sets = PrecheckRuleSetService(PrecheckRuleSetRepository(tmp_path / "precheck-rules.db"))
    rule_sets.import_rule_set(INVOICE_RULE_SET)
    materials = PrecheckMaterialService(PrecheckMaterialRepository(tmp_path / "materials.db"), settings)
    wrong_text = INVOICE_TEXT.replace("价税合计：113.00", "价税合计：130.00")
    material = materials.upload_material([("invoice.txt", wrong_text.encode("utf-8"))])

    async def extractor(material_value, pack):
        assert pack.key == "invoice"
        assert material_value["material_id"] == material["material_id"]
        return json.dumps({"facts": invoice_facts(total="130.00")}, ensure_ascii=False)

    reviews = PrecheckReviewService(
        PrecheckReviewRepository(tmp_path / "reviews.db"), rule_sets, materials, extractor=extractor,
    )
    result = asyncio.run(reviews.review(
        material["material_id"], INVOICE_RULE_SET["id"], INVOICE_RULE_SET["version"], "all", "all"
    ))
    assert result["status"] == "draft_ready"
    assert result["event"] == "all" and result["applicant"] == "all"
    items = {item["field"]: item for item in result["draft"]["items"]}
    assert len(items) == 8
    assert items["价税合计"]["statuses"] == ["计算错误"]
    assert result["draft"]["reviewable"] is True


def test_invoice_rule_authoring_session_can_publish(tmp_path):
    rule_sets = PrecheckRuleSetService(PrecheckRuleSetRepository(tmp_path / "precheck-rules.db"))

    async def responder(history, **kwargs):
        assert kwargs["pack"].key == "invoice"
        return "已理解发票预检需求，请确认金额与税额。"

    async def extractor(source, *, rule_set_id, version, pack, **kwargs):
        assert pack.key == "invoice"
        draft = copy.deepcopy(INVOICE_RULE_SET)
        draft.update({"id": rule_set_id, "version": version, "source": source, "domain": "invoice"})
        return {
            "ok": True, "draft": draft, "contract": {"contract_valid": True},
            "raw": json.dumps(draft, ensure_ascii=False), "error": None,
            "model": "test", "prompt_version": "test", "elapsed_ms": 1,
        }

    service = PrecheckRuleAuthoringService(
        RuleAuthoringRepository(tmp_path / "authoring.db"), rule_sets,
        responder=responder, extractor=extractor, model="test",
    )
    app = FastAPI()
    app.include_router(make_router(lambda: service))
    app.include_router(make_rule_sets_router(lambda: rule_sets))
    with TestClient(app) as client:
        created = client.post(
            "/api/precheck/rule-authoring/sessions",
            json={"message": INVOICE_RULE_SET["source"], "domain": "invoice"},
        )
        assert created.status_code == 201, created.text
        session = created.json()
        assert session["domain"] == "invoice"
        assert session["domain_config"]["label"] == "发票"
        drafted = client.post(f"/api/precheck/rule-authoring/sessions/{session['id']}/draft").json()
        assert drafted["status"] == "draft"
        assert drafted["latest_ok"] is True
        published = client.post(
            f"/api/precheck/rule-authoring/sessions/{session['id']}/publish",
            json={"revision": 1, "draft_sha": draft_digest(drafted["revisions"][0]["draft"])},
        )
        assert published.status_code == 200, published.text
        assert published.json()["publication"]["version"] == "1.0.0"
        versions = client.get("/api/precheck/rule-sets").json()["rule_sets"]
        assert versions[0]["domain"] == "invoice"
        domains = client.get("/api/precheck/rule-authoring/domains").json()["domains"]
        assert {row["key"] for row in domains} == {"activity_registration", "invoice"}
        bad = client.post(
            "/api/precheck/rule-authoring/sessions",
            json={"message": "无效领域", "domain": "unknown"},
        )
        assert bad.status_code == 422 and bad.json()["code"] == "invalid_domain"
