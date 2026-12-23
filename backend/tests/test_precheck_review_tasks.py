import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.precheck_review_service as review_module
from app.precheck_engine import build_draft as real_build_draft
from app.precheck_material_service import PrecheckMaterialService
from app.precheck_review_service import PrecheckReviewError, PrecheckReviewService
from app.precheck_rule_service import PrecheckRuleSetService
from app.precheck_worker_lock import PrecheckWorkerLock
from app.routes.precheck_reviews import make_router
from app.store.precheck_materials import PrecheckMaterialRepository
from app.store.precheck_reviews import PrecheckReviewRepository
from app.store.precheck_rules import PrecheckRuleSetRepository

ROOT = Path(__file__).resolve().parents[2]
RULE_SET = json.loads((ROOT / "examples/precheck-contract/rule-set.json").read_text(encoding="utf-8"))
BASE = "/api/precheck/reviews"


def material_extractor(material):
    text = material["files"][0]["text"]
    block_id = material["blocks"][0]["block_id"]
    lines = text.splitlines()
    facts = []
    for field in ("申请人姓名", "联系人邮箱", "手机号", "年龄"):
        line = next((row for row in lines if row.startswith(field + "：")), None)
        if line and line.split("：", 1)[1].strip():
            facts.append({"field": field, "present": True, "value": line.split("：", 1)[1],
                          "evidence": [{"block_id": block_id, "quote": line}]})
        else:
            facts.append({"field": field, "present": False, "value": None, "evidence": []})
    return json.dumps({"facts": facts}, ensure_ascii=False)


def setup(tmp_path, extractor=None):
    rules = PrecheckRuleSetService(PrecheckRuleSetRepository(tmp_path / "rules.db"))
    rules.import_rule_set(json.loads(json.dumps(RULE_SET)))
    materials = PrecheckMaterialService(PrecheckMaterialRepository(tmp_path / "materials.db"))

    async def default_extractor(material):
        return material_extractor(material)

    reviews = PrecheckReviewService(
        PrecheckReviewRepository(tmp_path / "reviews.db"), rules, materials,
        extractor=extractor or default_extractor, model="qwen4-test",
        options={"num_ctx": 16384}, extract_timeout=2, max_material_chars=48000,
        retention_days=30,
    )
    return rules, materials, reviews


def upload(materials, text):
    return materials.upload_material([("application.md", text.encode("utf-8"))])


def create(reviews, material, event="campus", applicant="student"):
    return asyncio.run(reviews.review(material["material_id"], RULE_SET["id"],
                                      RULE_SET["version"], event, applicant))


def seed_payload(review_id, status, *, updated_at=None, archived=False, confirmation=None):
    now = updated_at or datetime.now(timezone.utc).isoformat()
    return {
        "review_id": review_id, "status": status, "created_at": now, "updated_at": now,
        "archived": archived, "archived_at": now if archived else None,
        "material_id": "m" * 32, "rule_set_id": "RS-ACTIVITY-V2", "rule_set_version": "2.0.0",
        "event": "campus", "applicant": "student", "model": "qwen4-test",
        "steps": {"lookup": {"status": "succeeded", "attempts": 1},
                  "extract": {"status": "succeeded", "attempts": 1},
                  "validate": {"status": "succeeded", "attempts": 1},
                  "draft": {"status": "succeeded", "attempts": 1}},
        "draft": {"draft_id": "b" * 64, "items": [], "rule_citations": [],
                  "missing_evidence": [], "blocking": [], "reviewable": True},
        "confirmation": confirmation, "retry_count": 0,
    }


def test_task_list_filter_search_archive_delete_keeps_other_tasks(tmp_path):
    _, materials, reviews = setup(tmp_path)
    m1 = upload(materials, "申请人姓名：小林\n联系人邮箱：xiaolin@example.com\n手机号：13800000001")
    m2 = upload(materials, "申请人姓名：小王\n手机号：13800000002")
    r1 = create(reviews, m1)
    reviews.confirm(r1["review_id"], r1["draft"]["draft_id"])
    r2 = create(reviews, m2)

    listed = reviews.list()
    assert listed["total"] == 2
    assert {row["review_id"] for row in listed["reviews"]} == {r1["review_id"], r2["review_id"]}
    completed = reviews.list(status="completed")
    assert [row["review_id"] for row in completed["reviews"]] == [r1["review_id"]]
    assert [row["review_id"] for row in reviews.list(q="小林")["reviews"]] == [r1["review_id"]]
    assert [row["review_id"] for row in reviews.list(q="小王")["reviews"]] == [r2["review_id"]]
    assert [row["review_id"] for row in reviews.list(q=r2["review_id"][:8])["reviews"]] == [r2["review_id"]]
    summary = next(row for row in listed["reviews"] if row["review_id"] == r1["review_id"])
    assert summary["confirmed_at"] and summary["draft_id"] == r1["draft"]["draft_id"]

    archived = reviews.archive(r2["review_id"])
    assert archived["archived"] is True and archived["archived_at"]
    assert [row["review_id"] for row in reviews.list()["reviews"]] == [r1["review_id"]]
    assert [row["review_id"] for row in reviews.list(archived_only=True)["reviews"]] == [r2["review_id"]]
    assert {row["review_id"] for row in reviews.list(include_archived=True)["reviews"]} == {r1["review_id"], r2["review_id"]}
    assert reviews.archive(r2["review_id"], archived=False)["archived"] is False
    assert reviews.list()["total"] == 2

    deleted = reviews.delete(r2["review_id"])
    assert deleted == {"deleted": True, "review_id": r2["review_id"]}
    with pytest.raises(PrecheckReviewError) as exc:
        reviews.get(r2["review_id"])
    assert exc.value.status == 404
    saved_r1 = reviews.get(r1["review_id"])
    assert saved_r1["status"] == "completed" and saved_r1["confirmation"]["draft_id"] == r1["draft"]["draft_id"]
    with pytest.raises(PrecheckReviewError) as exc:
        reviews.delete("missing")
    assert exc.value.status == 404


def test_cancel_running_task_does_not_write_success_draft(tmp_path):
    started = asyncio.Event()

    async def slow_extractor(material):
        started.set()
        await asyncio.sleep(10)
        return material_extractor(material)

    _, materials, reviews = setup(tmp_path, slow_extractor)
    material = upload(materials, "申请人姓名：小林\n手机号：13800000001")

    async def scenario():
        task = asyncio.create_task(reviews.review(
            material["material_id"], RULE_SET["id"], RULE_SET["version"], "campus", "student"
        ))
        await asyncio.wait_for(started.wait(), 1)
        running = reviews.list()["reviews"][0]
        assert running["status"] == "running"
        cancelled = reviews.cancel(running["review_id"])
        assert cancelled["status"] == "cancelled"
        result = await asyncio.wait_for(task, 1)
        assert result["status"] == "cancelled"
        assert result["draft"] is None
        again = reviews.cancel(running["review_id"])
        assert again["status"] == "cancelled"
        stored = reviews.get(running["review_id"])
        assert stored["status"] == "cancelled" and stored["draft"] is None
        assert stored["steps"]["extract"]["status"] == "cancelled"
        with pytest.raises(PrecheckReviewError) as exc:
            reviews.confirm(running["review_id"], "0" * 64)
        assert exc.value.status == 409 and exc.value.code == "not_ready"

    asyncio.run(scenario())


def test_cancel_and_delete_reject_non_cancellable_or_running_tasks(tmp_path):
    _, materials, reviews = setup(tmp_path)
    material = upload(materials, "申请人姓名：小林\n手机号：13800000001")
    ready = create(reviews, material)
    with pytest.raises(PrecheckReviewError) as exc:
        reviews.cancel(ready["review_id"])
    assert exc.value.status == 409 and exc.value.code == "not_cancellable"
    preview = seed_payload("running-task", "running")
    reviews.repo.create(preview)
    with pytest.raises(PrecheckReviewError) as exc:
        reviews.archive("running-task")
    assert exc.value.status == 409 and exc.value.code == "task_running"
    with pytest.raises(PrecheckReviewError) as exc:
        reviews.delete("running-task")
    assert exc.value.status == 409 and exc.value.code == "task_running"


def test_retry_failed_extraction_and_skip_succeeded_steps(tmp_path, monkeypatch):
    calls = {"extract": 0}
    fail_first = {"value": True}

    async def flaky_extract(material):
        calls["extract"] += 1
        if fail_first["value"]:
            fail_first["value"] = False
            raise RuntimeError("model down")
        return material_extractor(material)

    _, materials, reviews = setup(tmp_path, flaky_extract)
    material = upload(materials, "申请人姓名：小林\n手机号：13800000001")
    with pytest.raises(PrecheckReviewError) as exc:
        create(reviews, material)
    assert exc.value.status == 502 and exc.value.code == "model_error"
    review_id = exc.value.detail["review_id"]
    failed = reviews.get(review_id)
    assert failed["status"] == "failed" and failed["steps"]["extract"]["error"] == "model_error"
    assert failed["steps"]["lookup"]["attempts"] == 1

    retried = asyncio.run(reviews.retry(review_id))
    assert retried["status"] == "draft_ready"
    assert retried["retry_count"] == 1
    assert retried["steps"]["lookup"]["attempts"] == 1
    assert retried["steps"]["extract"]["attempts"] == 2
    assert calls["extract"] == 2

    # A second retry is refused because the task already has a draft.
    with pytest.raises(PrecheckReviewError) as exc:
        asyncio.run(reviews.retry(review_id))
    assert exc.value.status == 409 and exc.value.code == "not_retryable"

    # Force failure at the draft step; retry must reuse facts and evaluation.
    calls["extract"] = 0
    draft_calls = {"count": 0}

    def flaky_build_draft(**kwargs):
        draft_calls["count"] += 1
        if draft_calls["count"] == 1:
            raise RuntimeError("draft boom")
        return real_build_draft(**kwargs)

    monkeypatch.setattr(review_module, "build_draft", flaky_build_draft)
    with pytest.raises(PrecheckReviewError) as exc:
        create(reviews, material)
    assert exc.value.status == 500 and exc.value.code == "step_failed"
    review_id = exc.value.detail["review_id"]
    failed = reviews.get(review_id)
    assert failed["steps"]["extract"]["status"] == "succeeded"
    assert failed["steps"]["validate"]["status"] == "succeeded"
    assert isinstance(failed["steps"]["validate"]["output"], dict)
    assert failed["steps"]["draft"]["status"] == "failed"
    # Note: create() also ran one extraction for the second review; reset counter before retry.
    before_retry = draft_calls["count"]
    retried = asyncio.run(reviews.retry(review_id))
    assert retried["status"] == "draft_ready"
    assert retried["retry_count"] == 1
    assert retried["steps"]["lookup"]["attempts"] == 1
    assert retried["steps"]["extract"]["attempts"] == 1
    assert retried["steps"]["validate"]["attempts"] == 1
    assert retried["steps"]["draft"]["attempts"] == 2
    assert draft_calls["count"] == before_retry + 1


def test_concurrent_retry_calls_only_run_extractor_once(tmp_path):
    state = {"calls": 0, "fail_first": True}

    async def extractor(material):
        state["calls"] += 1
        if state["fail_first"]:
            state["fail_first"] = False
            raise RuntimeError("first fails")
        await asyncio.sleep(0.05)
        return material_extractor(material)

    _, materials, reviews = setup(tmp_path, extractor)
    material = upload(materials, "申请人姓名：小林\n手机号：13800000001")
    with pytest.raises(PrecheckReviewError) as exc:
        create(reviews, material)
    review_id = exc.value.detail["review_id"]
    assert state["calls"] == 1

    async def concurrent():
        return await asyncio.gather(reviews.retry(review_id), reviews.retry(review_id), return_exceptions=True)

    first, second = asyncio.run(concurrent())
    results = [first, second]
    ready = [item for item in results if isinstance(item, dict) and item.get("status") == "draft_ready"]
    errors = [item for item in results if isinstance(item, PrecheckReviewError)]
    assert len(ready) == 1 and len(errors) == 1
    assert errors[0].status == 409 and errors[0].code == "already_running"
    assert state["calls"] == 2
    assert reviews.get(review_id)["status"] == "draft_ready"


def test_restart_recovery_marks_running_task_interrupted_and_retry_continues(tmp_path):
    rules, materials, old_reviews = setup(tmp_path)
    material = upload(materials, "申请人姓名：小林\n手机号：13800000001")
    review_id = "orphan-review"
    old_reviews.repo.create({
        "review_id": review_id, "status": "running",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "archived": False, "archived_at": None,
        "material_id": material["material_id"], "rule_set_id": RULE_SET["id"],
        "rule_set_version": RULE_SET["version"], "event": "campus", "applicant": "student",
        "model": "qwen4-test",
        "steps": {"lookup": {"status": "succeeded", "attempts": 1},
                  "extract": {"status": "running", "attempts": 1},
                  "validate": {"status": "pending", "attempts": 0},
                  "draft": {"status": "pending", "attempts": 0}},
        "draft": None, "retry_count": 0,
    })
    calls = {"count": 0}

    async def fresh_extractor(item):
        calls["count"] += 1
        return material_extractor(item)

    fresh = PrecheckReviewService(
        PrecheckReviewRepository(tmp_path / "reviews.db"), rules, materials,
        extractor=fresh_extractor, model="qwen4-test", extract_timeout=2,
    )
    assert fresh.recover_interrupted() == 1
    failed = fresh.get(review_id)
    assert failed["status"] == "failed"
    assert failed["error"]["code"] == "interrupted"
    assert failed["steps"]["extract"]["status"] == "failed"
    assert failed["steps"]["extract"]["error"] == "interrupted"

    resumed = asyncio.run(fresh.retry(review_id))
    assert resumed["status"] == "draft_ready"
    assert resumed["steps"]["lookup"]["attempts"] == 1
    assert resumed["steps"]["extract"]["attempts"] == 2
    assert resumed["retry_count"] == 1
    assert calls["count"] == 1


def test_cleanup_deletes_only_old_failed_cancelled_or_archived_tasks(tmp_path):
    _, materials, reviews = setup(tmp_path)
    material = upload(materials, "申请人姓名：小林\n手机号：13800000001")
    completed = create(reviews, material)
    reviews.confirm(completed["review_id"], completed["draft"]["draft_id"])
    old = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    payload = reviews.repo.get(completed["review_id"])
    payload["created_at"] = old
    payload["updated_at"] = old
    reviews.repo.save(payload)

    recent = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    seeds = {
        "old-failed": seed_payload("old-failed", "failed", updated_at=old),
        "old-cancelled": seed_payload("old-cancelled", "cancelled", updated_at=old),
        "old-archived-completed": seed_payload(
            "old-archived-completed", "completed", updated_at=old, archived=True,
            confirmation={"draft_id": "b" * 64, "confirmed_at": old}),
        "old-draft": seed_payload("old-draft", "draft_ready", updated_at=old),
        "recent-failed": seed_payload("recent-failed", "failed", updated_at=recent),
    }
    for payload in seeds.values():
        reviews.repo.create(payload)

    dry = reviews.cleanup(older_than_days=30, dry_run=True)
    assert dry["dry_run"] is True and dry["deleted"] == 0
    assert set(dry["review_ids"]) == {"old-failed", "old-cancelled", "old-archived-completed"}
    assert reviews.get("old-failed")["status"] == "failed"

    result = reviews.cleanup(older_than_days=30)
    assert result["deleted"] == 3 and result["matched"] == 3
    for removed in ("old-failed", "old-cancelled", "old-archived-completed"):
        with pytest.raises(PrecheckReviewError):
            reviews.get(removed)
    kept = reviews.get(completed["review_id"])
    assert kept["status"] == "completed"
    assert kept["confirmation"]["draft_id"] == completed["draft"]["draft_id"]
    assert reviews.get("old-draft")["status"] == "draft_ready"
    assert reviews.get("recent-failed")["status"] == "failed"


def test_http_task_routes_and_retry(tmp_path):
    state = {"calls": 0}

    async def extractor(material):
        state["calls"] += 1
        if state["calls"] == 1:
            raise RuntimeError("model unavailable")
        return material_extractor(material)

    _, materials, reviews = setup(tmp_path, extractor)
    material = upload(materials, "申请人姓名：小林\n手机号：13800000001")
    app = FastAPI()
    app.include_router(make_router(lambda: reviews))
    with TestClient(app) as c:
        created = c.post(BASE, json={
            "material_id": material["material_id"], "rule_set_id": RULE_SET["id"],
            "version": RULE_SET["version"], "event": "campus", "applicant": "student",
        })
        assert created.status_code == 502
        review_id = created.json()["detail"]["review_id"]
        listed = c.get(BASE, params={"status": "failed", "q": review_id[:8]})
        assert listed.status_code == 200 and listed.json()["total"] == 1
        retried = c.post(f"{BASE}/{review_id}/retry")
        assert retried.status_code == 200 and retried.json()["status"] == "draft_ready"
        confirmed = c.post(f"{BASE}/{review_id}/confirm", json={"draft_id": retried.json()["draft"]["draft_id"]})
        assert confirmed.status_code == 200 and confirmed.json()["status"] == "completed"
        blocked_cancel = c.post(f"{BASE}/{review_id}/cancel")
        assert blocked_cancel.status_code == 409 and blocked_cancel.json()["code"] == "not_cancellable"
        archived = c.post(f"{BASE}/{review_id}/archive")
        assert archived.status_code == 200 and archived.json()["archived"] is True
        assert c.get(BASE).json()["total"] == 0
        assert c.get(BASE, params={"archived_only": "true"}).json()["total"] == 1
        unarchived = c.post(f"{BASE}/{review_id}/unarchive")
        assert unarchived.status_code == 200 and unarchived.json()["archived"] is False
        assert c.post(f"{BASE}/cleanup", json={"older_than_days": 30, "dry_run": True}).status_code == 200
        assert c.post(f"{BASE}/cleanup", json={"older_than_days": -1}).status_code == 422
        deleted = c.delete(f"{BASE}/{review_id}")
        assert deleted.status_code == 200 and deleted.json()["deleted"] is True
        assert c.get(f"{BASE}/{review_id}").status_code == 404
        assert c.delete(f"{BASE}/{review_id}").status_code == 404
        assert c.post(f"{BASE}/cleanup", json={"extra": 1}).status_code == 422


def test_review_repository_migrates_old_schema_and_worker_lock(tmp_path):
    db_path = tmp_path / "legacy.db"
    payload = seed_payload("legacy", "completed", confirmation={"draft_id": "b" * 64,
                                                             "confirmed_at": datetime.now(timezone.utc).isoformat()})
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE precheck_reviews (id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL)")
    conn.execute("INSERT INTO precheck_reviews VALUES (?,?,?,?)",
                 ("legacy", "completed", payload["created_at"], json.dumps(payload, ensure_ascii=False)))
    conn.commit()
    conn.close()
    repo = PrecheckReviewRepository(db_path)
    loaded = repo.get("legacy")
    assert loaded["status"] == "completed" and loaded["archived"] is False
    assert repo.list_reviews()[0]["review_id"] == "legacy"
    repo.archive("legacy", datetime.now(timezone.utc).isoformat(), archived=True)
    assert repo.get("legacy")["archived"] is True

    first = PrecheckWorkerLock(tmp_path / "worker.lock")
    second = PrecheckWorkerLock(tmp_path / "worker.lock")
    first.acquire()
    try:
        with pytest.raises(RuntimeError):
            second.acquire()
    finally:
        first.release()
    second.acquire()
    second.release()
