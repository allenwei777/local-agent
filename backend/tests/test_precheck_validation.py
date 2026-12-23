import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from app.precheck_contract import check_rule_set

ROOT = Path(__file__).resolve().parents[2]
SET_DIR = ROOT / "examples" / "precheck-validation"


def test_frozen_validation_set_digest_and_offline_expectations():
    sealed = json.loads((SET_DIR / "SEALED.json").read_text(encoding="utf-8"))
    actual = {
        name: sha256((SET_DIR / name).read_bytes()).hexdigest()
        for name in ("rule-set.json", "conflict-rule-set.json", "cases.json")
    }
    assert actual == sealed["files"]
    combined = sha256(json.dumps(actual, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    assert combined == sealed["combined_sha256"]
    for name in ("rule-set.json", "conflict-rule-set.json"):
        rule_set = json.loads((SET_DIR / name).read_text(encoding="utf-8"))
        assert check_rule_set(rule_set)["contract_valid"] is True
    cases = json.loads((SET_DIR / "cases.json").read_text(encoding="utf-8"))
    assert [case["id"] for case in cases["cases"]] == [f"V{i:02d}" for i in range(1, 11)]
    assert cases["gate"]["max_false_pass_rate"] == 0.0
    assert sum(len(case["files"]) for case in cases["cases"]) >= 10


def test_validation_script_offline_passes_all_frozen_cases():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "eval-precheck-validation.py"), "--offline"],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["mode"] == "offline"
    assert payload["total_cases"] == 10
    assert payload["passed_cases"] == 10 and payload["all_passed"] is True
    assert all(row["passed"] for row in payload["cases"])
