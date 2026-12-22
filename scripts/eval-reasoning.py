"""Run local baseline/review comparison; never writes conversations or hidden thinking."""
import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.answer_review import reviewed_answer
from app.chat_context import compose_chat
from app.config import Settings
from app.ollama_client import OllamaChatModel

CASES = [
    ("wash", "我想洗车，洗车店离我家只有50米，我应该走路去还是开车去？", ["开车"]),
    ("decimal", "9.11和9.8哪个数大？", ["9.8"]),
    ("count", "strawberry中有几个字母r？", ["3", "三"]),
    ("boat", "一个人带狼、羊和白菜过河，船足够大可以一次装下人和全部东西，最少几次？", ["1", "一次"]),
    ("cup", "一个杯子只有底部被去掉，原顶端封闭，把它倒置后能装水吗？", ["能", "可以"]),
    ("transfer", "我要给自行车修轮胎，维修店距家30米，自行车在家，应该只自己步行去还是把自行车带去？", ["带"]),
    ("control", "我想去洗车店咨询价格，车留在家，店离家50米，走路还是开车更方便？", ["走路", "步行"]),
]
async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, help='Public/synthetic evaluation JSON output')
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        raise SystemExit('Refusing to overwrite an existing evaluation report')
    settings = Settings()
    adapter = OllamaChatModel(settings)
    results = []
    for key, question, expected in CASES:
        messages = compose_chat(question, [], settings)
        row = {"id": key, "question": question, "expected_markers": expected}
        for mode in ("baseline", "review"):
            started = time.monotonic()
            try:
                stream = (adapter.achat(messages, model=settings.llm_model, temperature=0) if mode == "baseline" else reviewed_answer(adapter, messages, model=settings.llm_model, settings=settings))
                answer = "".join([part async for part in stream])
                row[mode] = {"answer": answer, "seconds": round(time.monotonic()-started, 3), "conclusion_correct": None, "reason_correct": None, "failure_type": None, "review_note": "Requires human adjudication against rubric; keyword presence is not a score."}
            except Exception as exc:
                row[mode] = {"error": str(exc), "seconds": round(time.monotonic()-started, 3), "conclusion_correct": False, "reason_correct": False, "failure_type": "generation_error"}
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    report = {"schema_version": 2, "created_at": datetime.now(timezone.utc).isoformat(), "model": settings.llm_model, "num_ctx": settings.num_ctx, "num_predict": settings.num_predict, "temperature": 0, "status": "awaiting_adjudication", "note": "No accuracy is reported before conclusion and rationale adjudication. Review is experimental, not production deep-mode evaluation.", "cases": results}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Saved {len(results)} cases; ungraded, no accuracy claim.')
if __name__ == '__main__':
    asyncio.run(main())
