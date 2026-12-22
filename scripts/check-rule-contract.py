"""Offline Aim 2 Step 1 runner: references + negative/control experiments.

No model calls, application startup, database writes or dependency installation.
--input accepts {source, draft}; output never claims semantic correctness.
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
from app.rule_contract import MAX_JSON_BYTES, ContractError, check, load_json  # noqa: E402

CASES = ROOT / "examples" / "rule-contract" / "cases.json"


def read_input(path: Path):
    with path.open("rb") as handle:
        return load_json(handle.read(MAX_JSON_BYTES + 1))


def demo_report() -> dict:
    cases = read_input(CASES)
    results = [{"id": c["id"], **check(c["source"], c["draft"])} for c in cases]
    first = cases[0]
    mutations = []
    bad = copy.deepcopy(first["draft"])
    bad["rules"][0]["evidence"] = ["P999"]
    mutations.append(("unknown_paragraph", bad))
    bad = copy.deepcopy(first["draft"])
    bad["rules"][1]["id"] = bad["rules"][0]["id"]
    mutations.append(("duplicate_id", bad))
    bad = copy.deepcopy(first["draft"])
    bad["coverage"].pop()
    mutations.append(("coverage_gap", bad))
    bad = copy.deepcopy(first["draft"])
    bad["coverage"][1]["target_ids"] = ["R2"]
    mutations.append(("evidence_mismatch", bad))
    rejected = []
    for expected, bad in mutations:
        try:
            check(first["source"], bad)
        except ContractError as exc:
            if exc.code != expected:
                raise AssertionError(f"wrong rejection: {expected} != {exc.code}") from exc
            rejected.append({"case": expected, "rejected": True, "error": exc.as_dict()})
        else:
            raise AssertionError(f"bad draft accepted: {expected}")

    changed = copy.deepcopy(first["draft"])
    changed["coverage"].append({"paragraph_id": "P5", "kind": "background",
                                "target_ids": [], "reason": "复现用变更"})
    changed_hash = check(first["source"] + "\n补充说明。", changed)["snapshot_sha256"]
    if changed_hash == results[0]["snapshot_sha256"]:
        raise AssertionError("changed source retained snapshot hash")
    semantic_bad = copy.deepcopy(first["draft"])
    semantic_bad["rules"][1]["scope"] = "all"
    control = check(first["source"], semantic_bad)
    return {
        "scope": "contract_only_no_model",
        "python": platform.python_version(),
        "inputs": {"cases_sha256": hashlib.sha256(CASES.read_bytes()).hexdigest(),
                   "contract_sha256": hashlib.sha256(
                       (ROOT / "backend" / "app" / "rule_contract.py").read_bytes()).hexdigest()},
        "reference_examples": results,
        "negative_checks": rejected,
        "changed_source_changes_hash": True,
        "semantic_error_control": {"change": "student → all", **control,
                                   "meaning": "结构合法不代表原文语义正确；须独立人工核对"},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="校验自定义 JSON 对象，字段必须为 source 和 draft")
    args = parser.parse_args()
    try:
        if args.input is None:
            report = demo_report()
        else:
            obj = read_input(args.input)
            if type(obj) is not dict or set(obj) != {"source", "draft"}:
                raise ContractError("invalid_keys", "$", "输入必须且只能包含 source 与 draft")
            report = {"scope": "contract_only_no_model", **check(obj["source"], obj["draft"])}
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
