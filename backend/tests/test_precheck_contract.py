import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.precheck_contract import (
    MAX_MATERIAL_FILE_CHARS,
    MAX_RULE_SOURCE_CHARS,
    ContractError,
    check_material_case,
    check_rule_set,
    load_json,
)

ROOT = Path(__file__).resolve().parents[2]
RULE_SET = json.loads((ROOT / "examples/precheck-contract/rule-set.json").read_text(encoding="utf-8"))
MATERIALS = json.loads((ROOT / "examples/precheck-contract/materials.json").read_text(encoding="utf-8"))


def test_reference_rule_set_and_materials_are_structurally_valid():
    result = check_rule_set(RULE_SET)
    assert result["contract_valid"] is True
    assert result["rules"] == 9 and result["issues"] == 2 and result["paragraphs"] == 11
    assert result["semantic_review"] == "not_performed"
    assert result["confirmed"] is False and result["executed"] is False
    results = [check_material_case(item, RULE_SET) for item in MATERIALS]
    assert all(item["contract_valid"] for item in results)
    assert [item["expected_fields"] for item in results] == [3, 3, 4, 3, 3, 4]


def test_rule_set_snapshot_changes_with_source_and_version():
    before = check_rule_set(RULE_SET)["snapshot_sha256"]
    changed = copy.deepcopy(RULE_SET)
    changed["source"] += "\n补充说明。"
    changed["coverage"].append(
        {"paragraph_id": "P12", "kind": "background", "target_ids": [], "reason": "变更"}
    )
    assert check_rule_set(changed)["snapshot_sha256"] != before
    version = copy.deepcopy(RULE_SET)
    version["version"] = "2.0.1"
    assert check_rule_set(version)["snapshot_sha256"] != before


@pytest.mark.parametrize(("mutate", "code"), [
    (lambda r: r["rules"][0].__setitem__("evidence", ["P999"]), "unknown_paragraph"),
    (lambda r: r["rules"][1].__setitem__("id", "R1"), "duplicate_id"),
    (lambda r: r["coverage"].pop(), "coverage_gap"),
    (lambda r: r.__setitem__("source", r["source"] + "\n新增条款。"), "coverage_gap"),
    (lambda r: r["rules"][0].update(kind="format", constraint={"format": "email"}), "invalid_constraint"),
    (lambda r: r["rules"][1].__setitem__("kind", "required"), "invalid_constraint"),
    (lambda r: r["rules"][5].__setitem__("exception_of", "R1"), "invalid_exception"),
    (lambda r: r["rules"][5].__setitem__("scope", "all"), "invalid_exception"),
    (lambda r: r["coverage"][1].__setitem__("target_ids", ["R2"]), "evidence_mismatch"),
    (lambda r: r["issues"][0].__setitem__("related_rules", ["R999"]), "unknown_rule"),
    (lambda r: r.__setitem__("source", "a" * (MAX_RULE_SOURCE_CHARS + 1)), "invalid_text"),
])
def test_rule_set_rejects_structural_errors(mutate, code):
    bad = copy.deepcopy(RULE_SET)
    mutate(bad)
    with pytest.raises(ContractError) as exc:
        check_rule_set(bad)
    assert exc.value.code == code


@pytest.mark.parametrize(("mutate", "code"), [
    (lambda m: m["files"][0].__setitem__("text", m["files"][0]["text"] + "\n"), None),
    (lambda m: m["facts"][0].__setitem__("evidence", []), "missing_evidence"),
    (lambda m: m["facts"][0]["evidence"][0].__setitem__("quote", "不存在的内容"), "quote_mismatch"),
    (lambda m: m["facts"][0]["evidence"][0].__setitem__("file_id", "F9"), "unknown_file"),
    (lambda m: m["facts"][0]["evidence"][0].__setitem__("start_line", 99), "invalid_location"),
    (lambda m: m["facts"][1].update(present=True, evidence=[]), "missing_evidence"),
    (lambda m: m["facts"][1].update(present=False), "unexpected_evidence"),
    (lambda m: m["expected"]["fields"][0].__setitem__("statuses", ["通过"]), "unsupported_value"),
    (lambda m: m["expected"]["fields"][0].__setitem__("rule_ids", []), "invalid_expected"),
    (lambda m: m["expected"]["fields"][0].__setitem__("rule_ids", ["R999"]), "unknown_rule"),
    (lambda m: m["expected"]["fields"][0].__setitem__("field", "手机号"), "invalid_expected"),
    (lambda m: m.__setitem__("rule_set_version", "1.0.0"), "unknown_rule_set"),
    (lambda m: m["files"][0].__setitem__("text", "a" * (MAX_MATERIAL_FILE_CHARS + 1)), "invalid_text"),
])
def test_material_case_rejects_structural_errors(mutate, code):
    bad = copy.deepcopy(MATERIALS[0])
    if code is None:
        # A trailing newline does not change the referenced line content.
        assert check_material_case(bad, RULE_SET)["contract_valid"] is True
        return
    mutate(bad)
    with pytest.raises(ContractError) as exc:
        check_material_case(bad, RULE_SET)
    assert exc.value.code == code


def test_material_missing_fact_is_allowed_when_marked_absent():
    result = check_material_case(MATERIALS[1], RULE_SET)
    assert result["contract_valid"] is True
    assert MATERIALS[1]["facts"][1]["present"] is False


def test_structural_validity_does_not_prove_expected_outcome():
    bad = copy.deepcopy(MATERIALS[1])
    bad["expected"]["fields"][1]["statuses"] = ["齐全"]
    result = check_material_case(bad, RULE_SET)
    assert result["contract_valid"] is True
    assert result["semantic_review"] == "not_performed"
    assert result["executed"] is False


def test_strict_json_loader_rejects_duplicates_nan_and_oversize():
    with pytest.raises(ContractError) as exc:
        load_json('{"a": 1, "a": 2}')
    assert exc.value.code == "duplicate_key"
    with pytest.raises(ContractError) as exc:
        load_json('{"a": NaN}')
    assert exc.value.code == "invalid_json"
    with pytest.raises(ContractError) as exc:
        load_json(b"{" + b"a" * (512 * 1024))
    assert exc.value.code == "input_too_large"


def test_offline_cli_success_and_bad_input_exit_codes(tmp_path):
    script = ROOT / "scripts" / "check-precheck-contract.py"
    completed = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
    assert completed.returncode == 0
    report = json.loads(completed.stdout)
    assert report["scope"] == "contract_only_no_model"
    assert report["rule_set"]["contract_valid"] is True
    assert len(report["materials"]) == 6
    assert all(item["rejected"] for item in report["negative_checks"])
    assert report["semantic_outcome_control"]["contract_valid"] is True

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"rule_set": RULE_SET}), encoding="utf-8")
    rejected = subprocess.run([sys.executable, str(script), "--input", str(bad)],
                              capture_output=True, text=True, check=False)
    assert rejected.returncode == 2
    assert json.loads(rejected.stdout)["contract_valid"] is False
