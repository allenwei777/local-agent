import copy
import json
from pathlib import Path

import pytest

from app.precheck_engine import (
    PrecheckEngineError,
    build_draft,
    evaluate_rule_set,
    parse_fact_output,
)

ROOT = Path(__file__).resolve().parents[2]
RULE_SET = json.loads((ROOT / "examples/precheck-contract/rule-set.json").read_text(encoding="utf-8"))


def material_for(text):
    from app.precheck_material_service import build_blocks
    blocks = build_blocks("F1", text)
    return {
        "material_id": "a" * 32,
        "fingerprint_sha256": "b" * 64,
        "files": [{"file_id": "F1", "name": "application.md", "text": text, "blocks": blocks}],
        "blocks": blocks,
        "total_chars": len(text),
    }


def evidence(block_id, quote):
    return {"block_id": block_id, "quote": quote}


def fact(field, present, value=None, evidence_list=None):
    return {"field": field, "present": present, "value": value,
            "evidence": evidence_list or []}


def raw_facts(items):
    return json.dumps({"facts": items}, ensure_ascii=False)


def test_parse_fact_output_validates_quotes_and_maps_line_ranges():
    text = "申请人：小林\n联系人邮箱：xiaolin@example.com\n手机号：13800000001\n备注：无"
    material = material_for(text)
    block_id = material["blocks"][0]["block_id"]
    facts = parse_fact_output(raw_facts([
        fact("申请人姓名", True, "小林", [evidence(block_id, "申请人：小林")]),
        fact("联系人邮箱", True, "xiaolin@example.com", [evidence(block_id, "联系人邮箱：xiaolin@example.com")]),
        fact("手机号", True, "13800000001", [evidence(block_id, "手机号：13800000001")]),
        fact("年龄", False),
    ]), material)
    assert [f["field"] for f in facts] == ["申请人姓名", "联系人邮箱", "手机号", "年龄"]
    assert facts[0]["evidence"][0] == {
        "file_id": "F1", "block_id": block_id, "start_line": 1, "end_line": 1, "quote": "申请人：小林"}
    assert facts[1]["evidence"][0]["start_line"] == 2
    assert facts[2]["evidence"][0]["start_line"] == 3
    assert facts[3]["present"] is False and facts[3]["evidence"] == []


def test_parse_fact_output_rejects_bad_models():
    material = material_for("申请人：小林\n联系人邮箱：xiaolin@example.com\n手机号：13800000001")
    bid = material["blocks"][0]["block_id"]
    good = [
        fact("申请人姓名", True, "小林", [evidence(bid, "申请人：小林")]),
        fact("联系人邮箱", True, "xiaolin@example.com", [evidence(bid, "联系人邮箱：xiaolin@example.com")]),
        fact("手机号", True, "13800000001", [evidence(bid, "手机号：13800000001")]),
        fact("年龄", False),
    ]
    with pytest.raises(PrecheckEngineError) as exc:
        parse_fact_output("{bad", material)
    assert exc.value.code == "invalid_json"
    with pytest.raises(PrecheckEngineError) as exc:
        parse_fact_output(raw_facts(good[:3]), material)
    assert exc.value.code == "invalid_output"
    bad = copy.deepcopy(good)
    bad[0]["evidence"][0]["quote"] = "不存在"
    with pytest.raises(PrecheckEngineError) as exc:
        parse_fact_output(raw_facts(bad), material)
    assert exc.value.code == "quote_mismatch"
    bad = copy.deepcopy(good)
    bad[0]["evidence"] = []
    with pytest.raises(PrecheckEngineError) as exc:
        parse_fact_output(raw_facts(bad), material)
    assert exc.value.code == "missing_evidence"
    bad = copy.deepcopy(good)
    bad[0]["evidence"][0]["block_id"] = "F9:B9"
    with pytest.raises(PrecheckEngineError) as exc:
        parse_fact_output(raw_facts(bad), material)
    assert exc.value.code == "unknown_block"
    bad = copy.deepcopy(good)
    bad[3]["evidence"] = [evidence(bid, "备注：无")]
    with pytest.raises(PrecheckEngineError) as exc:
        parse_fact_output(raw_facts(bad), material)
    assert exc.value.code == "invalid_output"
    bad = copy.deepcopy(good)
    bad[1]["field"] = "申请人姓名"
    with pytest.raises(PrecheckEngineError) as exc:
        parse_fact_output(raw_facts(bad), material)
    assert exc.value.code == "invalid_output"


def facts_for(text, values=None, present=None):
    material = material_for(text)
    bid = material["blocks"][0]["block_id"]
    lines = text.splitlines()
    values = values or {}
    present = present or {}
    result = []
    for field in ("申请人姓名", "联系人邮箱", "手机号", "年龄"):
        value = values.get(field)
        if value is None:
            result.append({"field": field, "present": present.get(field, False),
                           "value": None, "evidence": []})
        else:
            line = next(row for row in lines if row.endswith(value))
            line_no = lines.index(line) + 1
            result.append({"field": field, "present": present.get(field, True), "value": value,
                           "evidence": [{"file_id": "F1", "block_id": bid,
                                         "start_line": line_no, "end_line": line_no, "quote": line}]})
    return result, material


def test_evaluate_rule_set_handles_complete_missing_format_range_and_evidence_gap():
    facts, material = facts_for(
        "申请人：小林\n联系人邮箱：xiaolin@example.com\n手机号：13800000001",
        {"申请人姓名": "小林", "联系人邮箱": "xiaolin@example.com", "手机号": "13800000001"},
    )
    result = evaluate_rule_set(RULE_SET, "campus", "student", facts)
    by_field = {item["field"]: item for item in result["items"]}
    assert list(by_field) == ["申请人姓名", "联系人邮箱", "手机号"]
    assert by_field["申请人姓名"]["statuses"] == ["齐全"]
    assert by_field["联系人邮箱"]["rule_ids"] == ["R3", "R4", "R5"]
    assert by_field["手机号"]["statuses"] == ["齐全"]
    assert result["missing_evidence"] == [] and result["blocking"] == []
    assert {c["rule_id"] for c in result["rule_citations"]} >= {"R1", "R3", "R8"}

    facts, _ = facts_for("申请人：小林\n手机号：13800000001",
                         {"申请人姓名": "小林", "手机号": "13800000001"})
    missing = evaluate_rule_set(RULE_SET, "campus", "student", facts)
    assert {i["field"]: i for i in missing["items"]}["联系人邮箱"]["statuses"] == ["缺项"]

    facts, _ = facts_for("申请人：王师傅\n手机号：13900000002\n年龄：15",
                         {"申请人姓名": "王师傅", "手机号": "13900000002", "年龄": "15"})
    staff = {i["field"]: i for i in evaluate_rule_set(RULE_SET, "community", "staff", facts)["items"]}
    assert staff["联系人邮箱"]["statuses"] == ["选填"]
    assert staff["联系人邮箱"]["rule_ids"] == ["R3", "R4", "R5", "R6"]
    assert staff["年龄"]["statuses"] == ["超出范围"]

    facts, _ = facts_for("申请人：小周\n联系人邮箱：not-an-email\n手机号：12345",
                         {"申请人姓名": "小周", "联系人邮箱": "not-an-email", "手机号": "12345"})
    bad = {i["field"]: i for i in evaluate_rule_set(RULE_SET, "lecture", "student", facts)["items"]}
    assert bad["联系人邮箱"]["statuses"] == ["格式错误"]
    assert bad["手机号"]["statuses"] == ["格式错误"]

    facts, _ = facts_for("申请人：小陈\n联系人邮箱：chen@example.com\n年龄：20",
                         {"申请人姓名": "小陈", "联系人邮箱": "chen@example.com", "年龄": "20"},
                         present={"手机号": None})
    gap = evaluate_rule_set(RULE_SET, "community", "student", facts)
    phone = {i["field"]: i for i in gap["items"]}["手机号"]
    assert phone["statuses"] == ["依据不全"] and phone["rule_ids"] == []
    assert gap["missing_evidence"] == ["手机号"] and "手机号" in gap["blocking"]


def test_evaluate_rule_set_detects_conflict_and_length_limit():
    conflict_rule = copy.deepcopy(RULE_SET)
    conflict_rule["rules"].append({
        "id": "R10", "field": "联系人邮箱", "event": "all", "scope": "all",
        "kind": "optional", "constraint": None, "exception_of": None, "evidence": ["P4"],
    })
    facts = [
        {"field": "申请人姓名", "present": True, "value": "小林", "evidence": []},
        {"field": "联系人邮箱", "present": True, "value": "xiaolin@example.com", "evidence": []},
        {"field": "手机号", "present": True, "value": "13800000001", "evidence": []},
        {"field": "年龄", "present": False, "value": None, "evidence": []},
    ]
    result = evaluate_rule_set(conflict_rule, "campus", "student", facts)
    assert {i["field"]: i for i in result["items"]}["联系人邮箱"]["statuses"] == ["规则冲突"]

    facts, _ = facts_for("申请人：林\n手机号：13800000001",
                         {"申请人姓名": "林", "手机号": "13800000001"})
    short = {i["field"]: i for i in evaluate_rule_set(RULE_SET, "campus", "student", facts)["items"]}
    assert short["申请人姓名"]["statuses"] == ["长度超限"]


def test_build_draft_is_deterministic_and_carries_dual_evidence():
    facts, material = facts_for(
        "申请人：小林\n联系人邮箱：xiaolin@example.com\n手机号：13800000001",
        {"申请人姓名": "小林", "联系人邮箱": "xiaolin@example.com", "手机号": "13800000001"},
    )
    evaluation = evaluate_rule_set(RULE_SET, "campus", "student", facts)
    first = build_draft(material=material, rule_set=RULE_SET, event="campus",
                        applicant="student", facts=facts, evaluation=evaluation)
    second = build_draft(material=material, rule_set=RULE_SET, event="campus",
                         applicant="student", facts=facts, evaluation=evaluation)
    assert first["draft_id"] == second["draft_id"]
    assert first["reviewable"] is True and first["missing_evidence"] == []
    item = first["items"][0]
    assert item["citations"] and item["rule_ids"]
    assert first["rule_citations"] and first["rule_set_issues"]
    changed = copy.deepcopy(facts)
    changed[0]["value"] = "小陈"
    third = build_draft(material=material, rule_set=RULE_SET, event="campus",
                        applicant="student", facts=changed, evaluation=evaluation)
    assert third["draft_id"] != first["draft_id"]
