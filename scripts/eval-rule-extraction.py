#!/usr/bin/env python3
"""Aim 2 Step 2 real-model baseline: one call per case, no repair, no cloud.

Writes docs/aim2/step2-baseline.json. Semantic scoring compares authored ground
truth with the raw model draft; it is not a general accuracy claim.
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.rule_contract import load_json  # noqa: E402
from app.rule_studio import extract_draft, semantic_score  # noqa: E402

HELD_OUT = [
    {
        "id": "A05",
        "source": "所有报名人必须填写申请人姓名。\n联系人邮箱为选填。",
        "draft": {
            "rules": [
                {"id": "R1", "field": "申请人姓名", "scope": "all", "requirement": "required", "exception_of": None, "evidence": ["P1"]},
                {"id": "R2", "field": "联系人邮箱", "scope": "all", "requirement": "optional", "exception_of": None, "evidence": ["P2"]},
            ],
            "issues": [],
            "coverage": [
                {"paragraph_id": "P1", "kind": "rule", "target_ids": ["R1"], "reason": ""},
                {"paragraph_id": "P2", "kind": "rule", "target_ids": ["R2"], "reason": ""},
            ],
        },
    },
    {
        "id": "A06",
        "source": "申请人姓名或联系人邮箱至少填写一项。",
        "draft": {
            "rules": [],
            "issues": [
                {"id": "Q1", "kind": "unsupported", "question": "这是跨字段二选一约束，当前必填性引擎无法表达，需人工处理。", "evidence": ["P1"], "related_rules": []}
            ],
            "coverage": [
                {"paragraph_id": "P1", "kind": "issue", "target_ids": ["Q1"], "reason": ""}
            ],
        },
    },
]


def load_cases(limit: int):
    rows = load_json((ROOT / "examples" / "rule-contract" / "cases.json").read_bytes())
    cases = [{"id": r["id"], "source": r["source"], "draft": r["draft"], "origin": "repo-example"} for r in rows]
    cases += [{**r, "origin": "held-out-authored"} for r in HELD_OUT]
    return cases[:limit]


def summarize(results):
    attempted = len(results)
    structurally_ok = sum(1 for r in results if r["contract_ok"])
    exact = sum(1 for r in results if r["score"]["recall"] == 1.0 and r["score"]["precision"] == 1.0)
    issue_ok = sum(1 for r in results if r["score"]["issue_kind_match"])
    return {
        "cases": attempted,
        "contract_pass": structurally_ok,
        "contract_pass_rate": round(structurally_ok / attempted, 4) if attempted else 0.0,
        "exact_rule_match": exact,
        "exact_rule_match_rate": round(exact / attempted, 4) if attempted else 0.0,
        "issue_kind_match": issue_ok,
        "total_elapsed_ms": sum(r["elapsed_ms"] for r in results),
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--model", default="qwen3:14b")
    parser.add_argument("--prompt", default="v2", choices=["v1", "v2"])
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    output = args.output or ROOT / "docs" / "aim2" / f"step2-baseline-{args.prompt}.json"
    results = []
    for case in load_cases(args.limit):
        outcome = await extract_draft(case["source"], model=args.model, prompt=args.prompt)
        results.append({
            "id": case["id"],
            "origin": case["origin"],
            "source": case["source"],
            "model": args.model,
            "prompt_version": outcome["prompt_version"],
            "contract_ok": bool(outcome["ok"]),
            "error": outcome["error"],
            "contract": outcome["contract"],
            "raw": outcome["raw"],
            "draft": outcome["draft"],
            "expected_rules": case["draft"]["rules"],
            "score": semantic_score(case["draft"], outcome["draft"]),
            "elapsed_ms": outcome["elapsed_ms"],
        })
        print(f'{case["id"]}: contract_ok={outcome["ok"]} error={outcome["error"]} '
              f'recall={results[-1]["score"]["recall"]} precision={results[-1]["score"]["precision"]}',
              flush=True)
    report = {
        "scope": "single-model, single-call, no repair, synthetic cases, local only",
        "model": args.model,
        "prompt": args.prompt,
        "note": "样例由提示词作者编写，不能作为泛化准确率；人工语义核对需另行记录。",
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "summary": summarize(results),
        "results": results,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
