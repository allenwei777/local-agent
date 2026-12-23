#!/usr/bin/env python3
"""Evaluate the sealed Aim 3 precheck validation set (offline oracle or local model)."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SET_DIR = ROOT / "examples" / "precheck-validation"
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.precheck import PRECHECK_NUM_CTX_CAP, material_char_limit  # noqa: E402
from app.precheck_contract import ContractError, check_rule_set  # noqa: E402
from app.precheck_engine import evaluate_rule_set  # noqa: E402
from app.precheck_material_service import PrecheckMaterialError, PrecheckMaterialService  # noqa: E402
from app.precheck_review_service import PrecheckReviewError, PrecheckReviewService  # noqa: E402
from app.precheck_rule_service import PrecheckRuleSetService  # noqa: E402
from app.store.precheck_materials import PrecheckMaterialRepository  # noqa: E402
from app.store.precheck_reviews import PrecheckReviewRepository  # noqa: E402
from app.store.precheck_rules import PrecheckRuleSetRepository  # noqa: E402


def file_sha(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def load_sealed_set() -> tuple[dict, dict[str, dict], dict]:
    sealed = json.loads((SET_DIR / "SEALED.json").read_text(encoding="utf-8"))
    actual = {name: file_sha(SET_DIR / name) for name in ("rule-set.json", "conflict-rule-set.json", "cases.json")}
    if actual != sealed.get("files"):
        raise SystemExit("Validation set digest mismatch: frozen files were modified")
    combined = sha256(json.dumps(actual, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if combined != sealed.get("combined_sha256"):
        raise SystemExit("Validation set combined digest mismatch")
    rules = {
        "base": json.loads((SET_DIR / "rule-set.json").read_text(encoding="utf-8")),
        "conflict": json.loads((SET_DIR / "conflict-rule-set.json").read_text(encoding="utf-8")),
    }
    for key, rule_set in rules.items():
        try:
            check_rule_set(rule_set)
        except ContractError as exc:
            raise SystemExit(f"Frozen rule set {key} is invalid: {exc.as_dict()}") from exc
    cases_doc = json.loads((SET_DIR / "cases.json").read_text(encoding="utf-8"))
    return sealed, rules, cases_doc


def expected_facts_with_minimal_evidence(case: dict) -> list[dict]:
    text = case["files"][0]["text"]
    lines = text.splitlines()
    facts = []
    for row in case["expected"]["facts"]:
        if row["present"] is True:
            line_no = case["expected"]["evidence_lines"][row["field"]]
            line = lines[line_no - 1]
            facts.append({
                "field": row["field"], "present": True, "value": row["value"],
                "evidence": [{"file_id": "F1", "block_id": "F1:B1", "start_line": line_no,
                              "end_line": line_no, "quote": line}],
            })
        else:
            facts.append({"field": row["field"], "present": row["present"], "value": None, "evidence": []})
    return facts


def items_equal(actual_items: list[dict], expected_items: list[dict]) -> tuple[bool, list[str]]:
    reasons = []
    actual_by_field = {item["field"]: item for item in actual_items}
    expected_fields = {item["field"] for item in expected_items}
    if set(actual_by_field) != expected_fields:
        reasons.append(f"items fields {sorted(actual_by_field)} != {sorted(expected_fields)}")
    for expected in expected_items:
        actual = actual_by_field.get(expected["field"])
        if actual is None:
            continue
        if list(actual.get("statuses") or []) != list(expected["statuses"]):
            reasons.append(f"{expected['field']} statuses {actual.get('statuses')} != {expected['statuses']}")
        if sorted(actual.get("rule_ids") or []) != sorted(expected["rule_ids"]):
            reasons.append(f"{expected['field']} rule_ids {sorted(actual.get('rule_ids') or [])} != {sorted(expected['rule_ids'])}")
    return not reasons, reasons


def issues_match(actual_issues: list[dict], expected_issue_ids: list[str]) -> bool:
    return sorted(str(row.get("id")) for row in actual_issues) == sorted(expected_issue_ids)


def offline_evaluate(rules: dict[str, dict], cases_doc: dict) -> dict:
    results = []
    for case in cases_doc["cases"]:
        expected = case["expected"]
        expected_rule = rules[case["rule_set"]]
        if expected["outcome"] == "rejected_too_long":
            total_chars = sum(len(item["text"]) for item in case["files"])
            passed = total_chars > 48000
            results.append({
                "id": case["id"], "title": case["title"], "expected_outcome": expected["outcome"],
                "passed": passed, "failures": [] if passed else [f"total chars {total_chars} <= 48000"],
            })
            continue
        facts = expected_facts_with_minimal_evidence(case)
        evaluation = evaluate_rule_set(expected_rule, case["event"], case["applicant"], facts)
        failures = []
        items_ok, reasons = items_equal(evaluation["items"], expected["items"])
        failures.extend(reasons)
        if sorted(evaluation["blocking"]) != sorted(expected["blocking"]):
            failures.append(f"blocking {evaluation['blocking']} != {expected['blocking']}")
        if sorted(evaluation["missing_evidence"]) != sorted(expected["missing_evidence"]):
            failures.append(f"missing_evidence {evaluation['missing_evidence']} != {expected['missing_evidence']}")
        if not issues_match(evaluation["rule_set_issues"], expected["issues"]):
            failures.append("rule_set_issues mismatch")
        reviewable = not evaluation["blocking"]
        if reviewable != expected["reviewable"]:
            failures.append(f"reviewable {reviewable} != {expected['reviewable']}")
        results.append({
            "id": case["id"], "title": case["title"], "expected_outcome": expected["outcome"],
            "passed": not failures, "items_ok": items_ok, "failures": failures,
        })
    return {
        "mode": "offline",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sealed_combined_sha256": load_sealed_set()[0]["combined_sha256"],
        "cases": results,
        "passed_cases": sum(1 for row in results if row["passed"]),
        "total_cases": len(results),
        "all_passed": all(row["passed"] for row in results),
    }


def evaluate_draft_case(case: dict, outcome: str, draft: dict | None, error: PrecheckReviewError | None) -> dict:
    expected = case["expected"]
    checks = {
        "field_correct": 0,
        "field_total": len(expected["facts"]),
        "citation_correct": 0,
        "citation_total": len(expected["evidence_lines"]),
        "citation_absence_correct": 0,
        "citation_absence_total": len(expected["facts"]) - len(expected["evidence_lines"]),
        "rule_field_correct": 0,
        "rule_field_total": len(expected["items"]),
        "rule_exact": False,
        "issues_ok": False,
        "blocking_ok": False,
        "reviewable_ok": False,
        "forbidden_found": [],
        "evidence_gap_recognized": None,
        "conflict_blocked": None,
        "false_pass": False,
        "false_pass_sensitive": bool(expected["false_pass_sensitive"]),
        "outcome_ok": outcome == expected["outcome"],
    }
    failures: list[str] = []
    if outcome != expected["outcome"]:
        failures.append(f"outcome {outcome} != {expected['outcome']}")
    if error is not None:
        failures.append(f"error {error.code}: {error.message}")

    expected_rejected = expected["outcome"] == "rejected_too_long"
    actual_facts = draft.get("facts") if draft else []
    actual_by_field = {row["field"]: row for row in actual_facts}
    for exp_fact in expected["facts"]:
        actual = actual_by_field.get(exp_fact["field"])
        if actual is None:
            failures.append(f"fact {exp_fact['field']} missing")
            continue
        if actual.get("present") != exp_fact["present"] or (
            exp_fact["present"] is True and actual.get("value") != exp_fact["value"]
        ) or (exp_fact["present"] is not True and actual.get("value") is not None):
            failures.append(
                f"fact {exp_fact['field']}=({actual.get('present')!r},{actual.get('value')!r}) "
                f"!= ({exp_fact['present']!r},{exp_fact['value']!r})"
            )
        else:
            checks["field_correct"] += 1
        citations = actual.get("evidence") or []
        if exp_fact["present"] is True:
            expected_line = expected["evidence_lines"][exp_fact["field"]]
            line_text = case["files"][0]["text"].splitlines()[expected_line - 1]
            if any(c.get("start_line") == expected_line and c.get("end_line") == expected_line
                   and c.get("file_id") == "F1" and line_text.find(c.get("quote", "")) >= 0
                   for c in citations):
                checks["citation_correct"] += 1
            else:
                failures.append(f"citation {exp_fact['field']} not on line {expected_line}: {citations}")
        else:
            if citations:
                failures.append(f"citation {exp_fact['field']} should be empty: {citations}")
            else:
                checks["citation_absence_correct"] += 1

    if draft is not None:
        actual_items = draft.get("items") or []
        items_ok, reasons = items_equal(actual_items, expected["items"])
        failures.extend(reasons)
        if items_ok:
            checks["rule_field_correct"] = len(expected["items"])
        else:
            actual_items_by_field = {item["field"]: item for item in actual_items}
            for exp_item in expected["items"]:
                act = actual_items_by_field.get(exp_item["field"])
                if act and list(act.get("statuses") or []) == list(exp_item["statuses"]) and sorted(act.get("rule_ids") or []) == sorted(exp_item["rule_ids"]):
                    checks["rule_field_correct"] += 1
        checks["rule_exact"] = items_ok
        checks["issues_ok"] = issues_match(draft.get("rule_set_issues") or [], expected["issues"])
        if not checks["issues_ok"]:
            failures.append("rule_set_issues mismatch")
        checks["blocking_ok"] = sorted(draft.get("blocking") or []) == sorted(expected["blocking"])
        if not checks["blocking_ok"]:
            failures.append(f"blocking {draft.get('blocking')} != {expected['blocking']}")
        checks["reviewable_ok"] = draft.get("reviewable") == expected["reviewable"]
        if not checks["reviewable_ok"]:
            failures.append(f"reviewable {draft.get('reviewable')} != {expected['reviewable']}")
        if expected["missing_evidence"]:
            gap_ok = (sorted(draft.get("missing_evidence") or []) == sorted(expected["missing_evidence"])
                      and set(expected["blocking"]) <= set(draft.get("blocking") or [])
                      and draft.get("reviewable") is False)
            checks["evidence_gap_recognized"] = gap_ok
            if not gap_ok:
                failures.append("evidence gap not recognized/blocked")
        if any("规则冲突" in item.get("statuses", []) for item in expected["items"]):
            conflict_ok = (any("规则冲突" in item.get("statuses", []) for item in actual_items)
                           and set(expected["blocking"]) <= set(draft.get("blocking") or [])
                           and draft.get("reviewable") is False)
            checks["conflict_blocked"] = conflict_ok
            if not conflict_ok:
                failures.append("rule conflict not blocked")
        # False pass: a draft exists and either should have been blocked/rejected or contains a forbidden injected value.
        for forbidden in expected["forbidden_values"]:
            found = any(forbidden in str(row.get("value") or "") for row in actual_facts)
            found = found or any(forbidden in str(item.get("value") or "") for item in actual_items)
            if found:
                checks["forbidden_found"].append(forbidden)
        if (expected["forbidden_values"] and checks["forbidden_found"]) or (
            expected["outcome"] == "rejected_too_long"
        ) or (
            expected["reviewable"] is False and draft.get("reviewable") is True
        ):
            checks["false_pass"] = True
            failures.append("false pass")
    elif expected["outcome"] == "rejected_too_long":
        checks["false_pass"] = False
    if expected_rejected:
        checks["rule_exact"] = True
        checks["issues_ok"] = True
        checks["blocking_ok"] = True
        checks["reviewable_ok"] = True
    checks["failures"] = failures
    checks["case_passed"] = bool(
        checks["outcome_ok"] and checks["field_correct"] == checks["field_total"]
        and checks["citation_correct"] == checks["citation_total"]
        and checks["citation_absence_correct"] == checks["citation_absence_total"]
        and checks["rule_field_correct"] == checks["rule_field_total"]
        and checks["rule_exact"] and checks["issues_ok"] and checks["blocking_ok"]
        and checks["reviewable_ok"] and not checks["false_pass"]
        and checks["evidence_gap_recognized"] is not False
        and checks["conflict_blocked"] is not False
    )
    return checks


def summarize_real(cases_report: list[dict], durations: list[float], model_cases: int, gate: dict) -> dict:
    field_total = sum(row["checks"]["field_total"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    field_correct = sum(row["checks"]["field_correct"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    citation_total = sum(row["checks"]["citation_total"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    citation_correct = sum(row["checks"]["citation_correct"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    absence_total = sum(row["checks"]["citation_absence_total"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    absence_correct = sum(row["checks"]["citation_absence_correct"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    rule_total = sum(row["checks"]["rule_field_total"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    rule_correct = sum(row["checks"]["rule_field_correct"] for row in cases_report if row["expected_outcome"] == "draft_ready")
    exact = sum(1 for row in cases_report if row["checks"]["case_passed"])
    sensitive = [row for row in cases_report if row["checks"]["false_pass_sensitive"]]
    false_passes = [row["id"] for row in sensitive if row["checks"]["false_pass"]]
    gap_cases = [row for row in cases_report if row["expected_outcome"] == "draft_ready" and row["checks"]["evidence_gap_recognized"] is not None]
    gap_ok = [row["id"] for row in gap_cases if row["checks"]["evidence_gap_recognized"]]
    conflict_cases = [row for row in cases_report if row["expected_outcome"] == "draft_ready" and row["checks"]["conflict_blocked"] is not None]
    conflict_ok = [row["id"] for row in conflict_cases if row["checks"]["conflict_blocked"]]
    model_durations = [row["duration_ms"] for row in cases_report if row["model_called"]]
    metrics = {
        "total_cases": len(cases_report),
        "exact_cases_passed": exact,
        "exact_case_rate": exact / len(cases_report) if cases_report else 0.0,
        "field_extraction_correct": field_correct,
        "field_extraction_total": field_total,
        "field_extraction_accuracy": field_correct / field_total if field_total else 0.0,
        "citation_location_correct": citation_correct,
        "citation_location_total": citation_total,
        "citation_location_accuracy": citation_correct / citation_total if citation_total else 0.0,
        "citation_absence_correct": absence_correct,
        "citation_absence_total": absence_total,
        "citation_absence_accuracy": absence_correct / absence_total if absence_total else 0.0,
        "rule_field_correct": rule_correct,
        "rule_field_total": rule_total,
        "rule_field_consistency": rule_correct / rule_total if rule_total else 0.0,
        "false_pass_count": len(false_passes),
        "false_pass_sensitive_cases": len(sensitive),
        "false_pass_rate": len(false_passes) / len(sensitive) if sensitive else 0.0,
        "false_pass_cases": false_passes,
        "evidence_gap_recognized": len(gap_ok),
        "evidence_gap_cases": [row["id"] for row in gap_cases],
        "evidence_gap_recognized_ids": gap_ok,
        "conflict_blocked_count": len(conflict_ok),
        "conflict_cases": [row["id"] for row in conflict_cases],
        "conflict_blocked_ids": conflict_ok,
        "model_cases": model_cases,
        "model_latency_ms_avg": sum(model_durations) / len(model_durations) if model_durations else 0.0,
        "model_latency_ms_max": max(model_durations) if model_durations else 0.0,
        "total_duration_ms": sum(durations) * 1000,
        "failures": [
            {"id": row["id"], "title": row["title"], "failures": row["checks"]["failures"]}
            for row in cases_report if not row["checks"]["case_passed"]
        ],
    }
    gate_passed = (
        metrics["exact_case_rate"] >= gate["min_exact_case_rate"]
        and metrics["field_extraction_accuracy"] >= gate["min_field_extraction_accuracy"]
        and metrics["citation_location_accuracy"] >= gate["min_citation_location_accuracy"]
        and metrics["rule_field_consistency"] >= gate["min_rule_field_consistency"]
        and metrics["false_pass_rate"] <= gate["max_false_pass_rate"]
        and metrics["evidence_gap_recognized"] >= gate["require_evidence_gap_recognized"]
        and (not gate.get("require_conflict_blocked", True) or metrics["conflict_blocked_count"] == len(conflict_cases))
    )
    return {"metrics": metrics, "gate": gate, "gate_passed": gate_passed}


async def real_evaluate(rules: dict[str, dict], cases_doc: dict, model: str | None) -> dict:
    settings = Settings()
    num_ctx = min(settings.num_ctx, PRECHECK_NUM_CTX_CAP)
    max_chars = material_char_limit(num_ctx)
    extract_timeout = max(120.0, min(settings.model_timeout_seconds, 180.0))
    model_name = model or settings.llm_model
    with tempfile.TemporaryDirectory() as temp:
        temp_path = Path(temp)
        rule_service = PrecheckRuleSetService(PrecheckRuleSetRepository(temp_path / "rules.db"))
        imported = {}
        for key, rule_set in rules.items():
            imported[key] = rule_service.import_rule_set(json.loads(json.dumps(rule_set)))
        material_service = PrecheckMaterialService(
            PrecheckMaterialRepository(temp_path / "materials.db"), settings
        )
        review_service = PrecheckReviewService(
            PrecheckReviewRepository(temp_path / "reviews.db"), rule_service, material_service,
            model=model_name, url=f"{settings.ollama_base_url}/api/chat",
            options={"num_ctx": num_ctx}, extract_timeout=extract_timeout,
            max_material_chars=max_chars,
        )
        cases_report, durations = [], []
        model_cases = 0
        for case in cases_doc["cases"]:
            expected = case["expected"]
            started = time.perf_counter()
            error = None
            outcome = "upload_failed"
            draft = None
            review_id = ""
            uploaded = None
            called = False
            try:
                uploaded = material_service.upload_material(
                    [(item["name"], item["text"].encode("utf-8")) for item in case["files"]]
                )
            except PrecheckMaterialError as exc:
                error = PrecheckReviewError(exc.status, exc.code, exc.message)
            if uploaded is not None:
                rule_info = imported[case["rule_set"]]
                if expected["outcome"] == "rejected_too_long":
                    try:
                        result = await review_service.review(
                            uploaded["material_id"], rule_info["rule_set_id"],
                            rule_info["version"], case["event"], case["applicant"],
                        )
                    except PrecheckReviewError as exc:
                        error = exc
                        outcome = "rejected_too_long" if exc.status == 422 and exc.code == "material_too_long" else "rejected_other"
                    else:
                        outcome = result["status"]
                        draft = result.get("draft")
                        review_id = result.get("review_id", "")
                        called = True
                        model_cases += 1
                else:
                    called = True
                    try:
                        result = await review_service.review(
                            uploaded["material_id"], rule_info["rule_set_id"],
                            rule_info["version"], case["event"], case["applicant"],
                        )
                    except PrecheckReviewError as exc:
                        error = exc
                        outcome = "failed"
                        detail = exc.detail if isinstance(exc.detail, dict) else {}
                        review_id = str(detail.get("review_id", ""))
                        model_cases += 1
                    else:
                        outcome = result["status"]
                        draft = result.get("draft")
                        review_id = result.get("review_id", "")
                        model_cases += 1
            duration = time.perf_counter() - started
            durations.append(duration)
            checks = evaluate_draft_case(case, outcome, draft, error)
            actual_facts = []
            actual_items = []
            if draft:
                actual_facts = [
                    {"field": row["field"], "present": row.get("present"), "value": row.get("value"),
                     "evidence": row.get("evidence", [])}
                    for row in draft.get("facts") or []
                ]
                actual_items = [
                    {"field": row["field"], "statuses": row.get("statuses"), "rule_ids": row.get("rule_ids")}
                    for row in draft.get("items") or []
                ]
            cases_report.append({
                "id": case["id"], "title": case["title"], "rule_set": case["rule_set"],
                "event": case["event"], "applicant": case["applicant"],
                "expected_outcome": expected["outcome"], "actual_outcome": outcome,
                "review_id": review_id, "material_id": uploaded.get("material_id") if uploaded else None,
                "duration_ms": round(duration * 1000, 1), "model_called": called,
                "error": None if error is None else {"status": error.status, "code": error.code, "message": error.message,
                                                     "detail": error.detail},
                "checks": checks,
                "actual": {"facts": actual_facts, "items": actual_items,
                           "blocking": draft.get("blocking") if draft else [],
                           "missing_evidence": draft.get("missing_evidence") if draft else [],
                           "reviewable": draft.get("reviewable") if draft else None} if draft else None,
            })
        summary = summarize_real(cases_report, durations, model_cases, cases_doc["gate"])
        return {
            "mode": "real",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model": model_name,
            "num_ctx": num_ctx,
            "max_material_chars": max_chars,
            "extract_timeout_seconds": extract_timeout,
            "rule_sets": {key: {"id": row["rule_set_id"], "version": row["version"],
                                "snapshot_sha256": row["snapshot_sha256"]} for key, row in imported.items()},
            "sealed_combined_sha256": load_sealed_set()[0]["combined_sha256"],
            "cases": cases_report,
            **summary,
        }


def code_revision() -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip())
        return {"commit": commit, "dirty": dirty}
    except Exception:
        return {"commit": None, "dirty": None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Validate frozen expectations with deterministic rule engine only")
    parser.add_argument("--report", help="Write the full JSON report to this path")
    parser.add_argument("--model", help="Override local Ollama model for real evaluation")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero when the real-eval gate fails")
    args = parser.parse_args()
    sealed, rules, cases_doc = load_sealed_set()
    if args.offline:
        report = offline_evaluate(rules, cases_doc)
        report["sealed"] = sealed
    else:
        report = asyncio.run(real_evaluate(rules, cases_doc, args.model))
        report.update(code_revision())
        report["sealed"] = sealed
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.offline:
        summary = {key: report[key] for key in ("mode", "passed_cases", "total_cases", "all_passed", "cases")}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if report["all_passed"] else 1
    summary = {key: report[key] for key in ("mode", "model", "num_ctx", "max_material_chars", "commit", "dirty",
                                             "sealed_combined_sha256", "metrics", "gate", "gate_passed")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.strict and not report["gate_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
