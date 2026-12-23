"""Offline Aim 3 Step 1 runner: rule set + material evidence contract checks.

No model calls, application startup, database writes or extra packages.
--input accepts {rule_set, materials}; structural validity is not semantic correctness.
"""

import argparse
import copy
import hashlib
import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.precheck_contract import (  # noqa: E402
    MAX_JSON_BYTES,
    ContractError,
    check_material_case,
    check_rule_set,
    load_json,
)

RULE_SET = ROOT / "examples" / "precheck-contract" / "rule-set.json"
MATERIALS = ROOT / "examples" / "precheck-contract" / "materials.json"


def read_input(path: Path):
    with path.open("rb") as handle:
        return load_json(handle.read(MAX_JSON_BYTES + 1))


def expect_rejected(code, fn, value, *args, **kwargs) -> dict:
    try:
        fn(value, *args, **kwargs)
    except ContractError as exc:
        if exc.code != code:
            raise AssertionError(f"wrong rejection: {code} != {exc.code}") from exc
        return {"case": code, "rejected": True, "error": exc.as_dict()}
    raise AssertionError(f"bad contract accepted: {code}")


def demo_report() -> dict:
    rule_set = read_input(RULE_SET)
    materials = read_input(MATERIALS)
    rule_result = check_rule_set(rule_set)
    material_results = [{"id": item["id"], **check_material_case(item, rule_set)}
                        for item in materials]

    rule_bad = copy.deepcopy(rule_set)
    rule_bad["rules"][0]["evidence"] = ["P999"]
    rule_bad2 = copy.deepcopy(rule_set)
    rule_bad2["rules"][1]["id"] = rule_bad2["rules"][0]["id"]
    rule_bad3 = copy.deepcopy(rule_set)
    rule_bad3["coverage"].pop()
    rule_bad4 = copy.deepcopy(rule_set)
    rule_bad4["rules"][0]["kind"] = "format"
    rule_bad4["rules"][0]["constraint"] = {"format": "email"}
    rule_bad5 = copy.deepcopy(rule_set)
    rule_bad5["rules"][5]["exception_of"] = "R1"
    negatives = [
        expect_rejected("unknown_paragraph", check_rule_set, rule_bad),
        expect_rejected("duplicate_id", check_rule_set, rule_bad2),
        expect_rejected("coverage_gap", check_rule_set, rule_bad3),
        expect_rejected("invalid_constraint", check_rule_set, rule_bad4),
        expect_rejected("invalid_exception", check_rule_set, rule_bad5),
    ]

    m1 = materials[0]
    bad_quote = copy.deepcopy(m1)
    bad_quote["facts"][0]["evidence"][0]["quote"] = "申请人：不存在"
    bad_evidence = copy.deepcopy(m1)
    bad_evidence["facts"][0]["evidence"] = []
    bad_file = copy.deepcopy(m1)
    bad_file["facts"][0]["evidence"][0]["file_id"] = "F9"
    bad_status = copy.deepcopy(m1)
    bad_status["expected"]["fields"][0]["statuses"] = ["通过"]
    bad_rule = copy.deepcopy(m1)
    bad_rule["expected"]["fields"][0]["rule_ids"] = ["R999"]
    negatives += [
        expect_rejected("quote_mismatch", check_material_case, bad_quote, rule_set),
        expect_rejected("missing_evidence", check_material_case, bad_evidence, rule_set),
        expect_rejected("unknown_file", check_material_case, bad_file, rule_set),
        expect_rejected("unsupported_value", check_material_case, bad_status, rule_set),
        expect_rejected("unknown_rule", check_material_case, bad_rule, rule_set),
    ]

    changed_rule_set = copy.deepcopy(rule_set)
    changed_rule_set["source"] += "\n补充说明。"
    changed_rule_set["coverage"].append(
        {"paragraph_id": "P12", "kind": "background", "target_ids": [], "reason": "复现用变更"}
    )
    changed_hash = check_rule_set(changed_rule_set)["snapshot_sha256"]
    if changed_hash == rule_result["snapshot_sha256"]:
        raise AssertionError("changed rule source retained snapshot hash")

    # Structural validity does not prove semantic correctness: flipping an expected
    # outcome still passes the contract, so semantic review and evaluation stay separate.
    semantic_bad = copy.deepcopy(materials[1])
    semantic_bad["expected"]["fields"][1]["statuses"] = ["齐全"]
    semantic_control = check_material_case(semantic_bad, rule_set)

    return {
        "scope": "contract_only_no_model",
        "python": platform.python_version(),
        "inputs": {
            "rule_set_sha256": hashlib.sha256(RULE_SET.read_bytes()).hexdigest(),
            "materials_sha256": hashlib.sha256(MATERIALS.read_bytes()).hexdigest(),
            "contract_sha256": hashlib.sha256(
                (ROOT / "backend" / "app" / "precheck_contract.py").read_bytes()
            ).hexdigest(),
        },
        "rule_set": rule_result,
        "materials": material_results,
        "negative_checks": negatives,
        "changed_source_changes_hash": True,
        "semantic_outcome_control": {
            "change": "M02 邮箱预期从缺项改为齐全",
            **semantic_control,
            "meaning": "结构检查不判定材料事实或业务结论，须独立语义核验与后续执行引擎",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="校验自定义 {rule_set, materials} JSON")
    args = parser.parse_args()
    try:
        if args.input is None:
            report = demo_report()
        else:
            obj = read_input(args.input)
            if type(obj) is not dict or set(obj) != {"rule_set", "materials"}:
                raise ContractError("invalid_keys", "$", "输入必须且只能包含 rule_set 与 materials")
            rule_result = check_rule_set(obj["rule_set"])
            material_results = [
                {"id": item["id"], **check_material_case(item, obj["rule_set"])}
                for item in obj["materials"]
            ]
            report = {"scope": "contract_only_no_model", "rule_set": rule_result,
                      "materials": material_results}
    except ContractError as exc:
        print(json.dumps({"scope": "contract_only_no_model", "contract_valid": False,
                          "error": exc.as_dict()}, ensure_ascii=False, indent=2))
        return 2
    except OSError:
        print(json.dumps({"contract_valid": False, "error": {"code": "input_unreadable",
                          "message": "无法读取输入文件"}}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
