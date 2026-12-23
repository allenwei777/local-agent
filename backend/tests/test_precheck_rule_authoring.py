"""API and publication tests for conversational precheck rule authoring."""

import copy
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.precheck_rule_authoring import draft_digest, normalize_coverage
from app.precheck_rule_authoring_service import PrecheckRuleAuthoringService
from app.precheck_rule_service import PrecheckRuleSetService
from app.routes.precheck_rule_authoring import make_router
from app.routes.precheck_rule_sets import make_router as make_rule_sets_router
from app.store.precheck_rule_authoring import RuleAuthoringRepository
from app.store.precheck_rules import PrecheckRuleSetRepository

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = json.loads((ROOT / "examples" / "precheck-contract" / "rule-set.json").read_text(encoding="utf-8"))


def make_draft(*, rule_set_id: str, version: str, source: str) -> dict:
    draft = copy.deepcopy(SAMPLE)
    draft["id"] = rule_set_id
    draft["version"] = version
    draft["source"] = source
    return draft


def outcome(draft, ok=True, error=None):
    return {
        "ok": ok,
        "draft": draft,
        "contract": {"contract_valid": ok, "snapshot_sha256": "a" * 64},
        "raw": json.dumps(draft, ensure_ascii=False),
        "error": error,
        "model": "test-model",
        "prompt_version": "test-prompt",
        "elapsed_ms": 3,
    }


@pytest.fixture()
def client(tmp_path):
    rule_sets = PrecheckRuleSetService(
        PrecheckRuleSetRepository(tmp_path / "precheck-rules.db")
    )

    async def responder(history, **kwargs):
        assert history[-1]["role"] == "user"
        return "已理解，还需要确认：工作人员邮箱是否选填？"

    async def extractor(source, *, rule_set_id, version, **kwargs):
        return outcome(make_draft(rule_set_id=rule_set_id, version=version, source=source))

    service = PrecheckRuleAuthoringService(
        RuleAuthoringRepository(tmp_path / "precheck-rule-authoring.db"),
        rule_sets,
        responder=responder,
        extractor=extractor,
        model="test-model",
    )
    app = FastAPI()
    app.include_router(make_router(lambda: service))
    app.include_router(make_rule_sets_router(lambda: rule_sets))
    with TestClient(app) as test_client:
        test_client.service = service
        test_client.rule_sets = rule_sets
        yield test_client


def create(client):
    response = client.post(
        "/api/precheck/rule-authoring/sessions",
        json={"message": SAMPLE["source"]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_conversation_and_source_update(client):
    session = create(client)
    assert session["rule_set_id"].startswith("RS-AUTH-")
    assert session["status"] == "chatting"
    assert [row["role"] for row in session["messages"]] == ["user", "assistant"]
    assert "工作人员邮箱" in session["messages"][-1]["content"]
    assert client.get("/api/precheck/rule-authoring/sessions").json()["sessions"][0]["id"] == session["id"]
    assert client.get("/api/precheck/rule-authoring/sessions/nope").status_code == 404

    updated = client.post(
        f"/api/precheck/rule-authoring/sessions/{session['id']}/messages",
        json={"message": "工作人员可以不填写联系人邮箱。"},
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["source"].endswith("工作人员可以不填写联系人邮箱。")
    assert [row["role"] for row in body["messages"]] == ["user", "assistant", "user", "assistant"]

    unchanged = client.put(
        f"/api/precheck/rule-authoring/sessions/{session['id']}/source",
        json={"source": body["source"]},
    )
    assert unchanged.status_code == 409 and unchanged.json()["code"] == "unchanged"
    changed = client.put(
        f"/api/precheck/rule-authoring/sessions/{session['id']}/source",
        json={"source": "所有报名人必须填写手机号。"},
    )
    assert changed.status_code == 200
    assert changed.json()["source"] == "所有报名人必须填写手机号。"
    assert changed.json()["status"] == "chatting"


def test_generate_revise_confirm_and_publish(client):
    session = create(client)
    key = session["id"]
    drafted = client.post(f"/api/precheck/rule-authoring/sessions/{key}/draft")
    assert drafted.status_code == 200, drafted.text
    body = drafted.json()
    assert body["status"] == "draft"
    assert body["latest_revision"] == 1
    assert body["latest_ok"] is True
    assert body["needs_publish"] is True
    assert body["revisions"][0]["draft"]["id"] == body["rule_set_id"]

    changed = copy.deepcopy(body["revisions"][0]["draft"])
    changed["title"] = "人工修订后的规则集"
    changed["version"] = "9.9.9"  # Server owns the version and normalizes it.
    saved = client.post(
        f"/api/precheck/rule-authoring/sessions/{key}/revisions",
        json={"base_revision": 1, "draft": changed, "note": "修改标题"},
    )
    assert saved.status_code == 201, saved.text
    saved_body = saved.json()
    assert saved_body["latest_revision"] == 2
    assert saved_body["revisions"][-1]["draft"]["title"] == "人工修订后的规则集"
    assert saved_body["revisions"][-1]["draft"]["version"] == "1.0.0"

    stale = client.post(
        f"/api/precheck/rule-authoring/sessions/{key}/revisions",
        json={"base_revision": 1, "draft": changed},
    )
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"

    sha = saved_body["latest_draft_sha"]
    wrong = client.post(
        f"/api/precheck/rule-authoring/sessions/{key}/publish",
        json={"revision": 2, "draft_sha": "0" * 64},
    )
    assert wrong.status_code == 409 and wrong.json()["code"] == "digest_mismatch"

    published = client.post(
        f"/api/precheck/rule-authoring/sessions/{key}/publish",
        json={"revision": 2, "draft_sha": sha},
    )
    assert published.status_code == 200, published.text
    published_body = published.json()
    assert published_body["status"] == "published"
    assert published_body["latest_published"] is True
    assert published_body["publication"]["version"] == "1.0.0"
    assert published_body["publication"]["rule_set_id"] == body["rule_set_id"]

    versions = client.get("/api/precheck/rule-sets").json()["rule_sets"]
    assert len(versions) == 1
    assert versions[0]["rule_set_id"] == body["rule_set_id"]
    assert versions[0]["version"] == "1.0.0"
    assert versions[0]["active"] is True

    again = client.post(
        f"/api/precheck/rule-authoring/sessions/{key}/publish",
        json={"revision": 2, "draft_sha": sha},
    )
    assert again.status_code == 200
    assert len(again.json()["publications"]) == 1

    # Editing after publication creates a new draft version; the frozen version stays intact.
    next_draft = copy.deepcopy(saved_body["revisions"][-1]["draft"])
    next_draft["title"] = "第二版规则集"
    revised = client.post(
        f"/api/precheck/rule-authoring/sessions/{key}/revisions",
        json={"base_revision": 2, "draft": next_draft},
    )
    assert revised.status_code == 201, revised.text
    revised_body = revised.json()
    assert revised_body["revisions"][-1]["draft"]["version"] == "1.0.1"
    second = client.post(
        f"/api/precheck/rule-authoring/sessions/{key}/publish",
        json={"revision": 3, "draft_sha": revised_body["latest_draft_sha"]},
    )
    assert second.status_code == 200, second.text
    all_versions = client.get("/api/precheck/rule-sets").json()["rule_sets"]
    assert [row["version"] for row in all_versions] == ["1.0.0", "1.0.1"]
    assert all_versions[0]["title"] == "人工修订后的规则集"
    assert all_versions[1]["title"] == "第二版规则集"


def test_revision_rejects_contract_and_system_fields(client):
    session = create(client)
    drafted = client.post(f"/api/precheck/rule-authoring/sessions/{session['id']}/draft").json()
    draft = copy.deepcopy(drafted["revisions"][0]["draft"])

    changed_id = copy.deepcopy(draft)
    changed_id["id"] = "OTHER"
    response = client.post(
        f"/api/precheck/rule-authoring/sessions/{session['id']}/revisions",
        json={"base_revision": 1, "draft": changed_id},
    )
    assert response.status_code == 422 and response.json()["code"] == "invalid_draft"

    changed_source = copy.deepcopy(draft)
    changed_source["source"] = "篡改后的需求原文"
    response = client.post(
        f"/api/precheck/rule-authoring/sessions/{session['id']}/revisions",
        json={"base_revision": 1, "draft": changed_source},
    )
    assert response.status_code == 422 and response.json()["code"] == "invalid_draft"

    broken = copy.deepcopy(draft)
    broken["rules"][0]["field"] = "证件号"
    response = client.post(
        f"/api/precheck/rule-authoring/sessions/{session['id']}/revisions",
        json={"base_revision": 1, "draft": broken},
    )
    assert response.status_code == 422 and response.json()["code"] == "invalid_draft"
    assert response.json()["detail"]["path"].endswith(".field")


def test_generation_failure_is_visible_and_not_publishable(tmp_path):
    rule_sets = PrecheckRuleSetService(PrecheckRuleSetRepository(tmp_path / "rules.db"))

    async def responder(history, **kwargs):
        return "继续补充需求"

    async def extractor(source, *, rule_set_id, version, **kwargs):
        return outcome(None, ok=False, error="invalid_json")

    service = PrecheckRuleAuthoringService(
        RuleAuthoringRepository(tmp_path / "authoring.db"), rule_sets,
        responder=responder, extractor=extractor, model="test-model",
    )
    app = FastAPI()
    app.include_router(make_router(lambda: service))
    with TestClient(app) as client:
        session = client.post(
            "/api/precheck/rule-authoring/sessions",
            json={"message": "申请人姓名必填。"},
        ).json()
        failed = client.post(f"/api/precheck/rule-authoring/sessions/{session['id']}/draft").json()
        assert failed["status"] == "failed"
        assert failed["revisions"][0]["ok"] is False
        assert failed["revisions"][0]["extraction"]["error"] == "invalid_json"
        refused = client.post(
            f"/api/precheck/rule-authoring/sessions/{session['id']}/publish",
            json={"revision": 1, "draft_sha": "0" * 64},
        )
        assert refused.status_code == 409 and refused.json()["code"] == "invalid_draft"


def test_model_reply_failure_keeps_saved_requirement(tmp_path):
    rule_sets = PrecheckRuleSetService(PrecheckRuleSetRepository(tmp_path / "rules.db"))

    async def responder(history, **kwargs):
        raise RuntimeError("ollama unavailable")

    service = PrecheckRuleAuthoringService(
        RuleAuthoringRepository(tmp_path / "authoring.db"), rule_sets,
        responder=responder, model="test-model",
    )
    app = FastAPI()
    app.include_router(make_router(lambda: service))
    with TestClient(app) as client:
        response = client.post(
            "/api/precheck/rule-authoring/sessions",
            json={"message": "申请人姓名必填。"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["source"] == "申请人姓名必填。"
        assert body["status"] == "chatting"
        assert body["error"] == "model_error"
        assert body["messages"][-1]["role"] == "assistant"


def test_coverage_normalization_only_derives_bookkeeping():
    source = "所有报名人必须填写申请人姓名。\n这是背景说明。"
    body = {
        "title": "测试",
        "rules": [{
            "id": "R1", "field": "申请人姓名", "event": "all", "scope": "all",
            "kind": "required", "constraint": None, "exception_of": None, "evidence": ["P1"],
        }],
        "issues": [],
        "coverage": [],
    }
    normalized, changed, ops = normalize_coverage(source, body)
    assert changed is True
    assert normalized["rules"] == body["rules"]
    assert normalized["coverage"] == [
        {"paragraph_id": "P1", "kind": "rule", "target_ids": ["R1"], "reason": ""},
        {"paragraph_id": "P2", "kind": "background", "target_ids": [], "reason": "未产生规则或问题"},
    ]
    assert ops == ["P1:rule", "P2:background"]


def test_draft_digest_changes_with_rule_content():
    draft = make_draft(rule_set_id="RS-1", version="1.0.0", source="来源")
    other = copy.deepcopy(draft)
    other["title"] = "另一个标题"
    assert draft_digest(draft) != draft_digest(other)
    assert len(draft_digest(draft)) == 64
