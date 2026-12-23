import copy
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.precheck_rule_service import PrecheckRuleSetError, PrecheckRuleSetService
from app.routes.precheck_rule_sets import make_router
from app.store.precheck_rules import PrecheckRuleSetRepository

ROOT = Path(__file__).resolve().parents[2]
RULE_SET = json.loads((ROOT / "examples/precheck-contract/rule-set.json").read_text(encoding="utf-8"))
BASE = "/api/precheck/rule-sets"


def service(tmp_path):
    repo = PrecheckRuleSetRepository(tmp_path / "precheck-rules.db")
    return PrecheckRuleSetService(repo), repo


def client(svc):
    app = FastAPI()
    app.include_router(make_router(lambda: svc))
    return TestClient(app)


def test_import_freezes_version_auto_activates_first_and_readback_matches(tmp_path):
    svc, repo = service(tmp_path)
    result = svc.import_rule_set(copy.deepcopy(RULE_SET))
    assert result["rule_set_id"] == RULE_SET["id"]
    assert result["version"] == RULE_SET["version"]
    assert result["active"] is True
    assert result["snapshot_sha256"]
    assert result["created_at"]
    assert result["rule_set"] == RULE_SET
    assert repo.active_version(RULE_SET["id"]) == RULE_SET["version"]

    read = svc.get_version(RULE_SET["id"], RULE_SET["version"])
    assert read["rule_set"] == RULE_SET
    assert read["snapshot_sha256"] == result["snapshot_sha256"]
    assert read["contract_valid"] is True
    assert svc.list_versions()["active"] == {RULE_SET["id"]: RULE_SET["version"]}


def test_invalid_rule_set_is_rejected_before_write(tmp_path):
    svc, repo = service(tmp_path)
    bad = copy.deepcopy(RULE_SET)
    bad["coverage"].pop()
    with pytest.raises(PrecheckRuleSetError) as exc:
        svc.import_rule_set(bad)
    assert exc.value.status == 422 and exc.value.code == "invalid_rule_set"
    assert exc.value.detail["code"] == "coverage_gap"
    assert svc.list_versions("RS-ACTIVITY-V2")["rule_sets"] == []
    assert not repo.exists(RULE_SET["id"], RULE_SET["version"])


def test_duplicate_version_cannot_overwrite_frozen_content(tmp_path):
    svc, _ = service(tmp_path)
    svc.import_rule_set(copy.deepcopy(RULE_SET))
    changed = copy.deepcopy(RULE_SET)
    changed["title"] = "被改写的新标题"
    with pytest.raises(PrecheckRuleSetError) as exc:
        svc.import_rule_set(changed)
    assert exc.value.status == 409 and exc.value.code == "version_exists"
    read = svc.get_version(RULE_SET["id"], RULE_SET["version"])
    assert read["title"] == RULE_SET["title"]
    assert read["rule_set"] == RULE_SET


def test_multiple_versions_keep_history_and_can_switch_active(tmp_path):
    svc, _ = service(tmp_path)
    svc.import_rule_set(copy.deepcopy(RULE_SET))
    first_sha = svc.get_version(RULE_SET["id"], RULE_SET["version"])["snapshot_sha256"]
    second = copy.deepcopy(RULE_SET)
    second["version"] = "2.0.1"
    second["title"] = "活动报名材料预审规则集（第二版）"
    imported = svc.import_rule_set(second)
    assert imported["active"] is False
    listed = svc.list_versions(RULE_SET["id"])
    assert [row["version"] for row in listed["rule_sets"]] == ["2.0.0", "2.0.1"]
    assert listed["active"] == {RULE_SET["id"]: "2.0.0"}
    activated = svc.activate(RULE_SET["id"], "2.0.1")
    assert activated["active"] is True
    listed = svc.list_versions(RULE_SET["id"])
    assert listed["active"] == {RULE_SET["id"]: "2.0.1"}
    old = svc.get_version(RULE_SET["id"], "2.0.0")
    assert old["active"] is False and old["snapshot_sha256"] == first_sha
    assert old["rule_set"] == RULE_SET


def test_frozen_version_modification_is_rejected_and_missing_is_404(tmp_path):
    svc, _ = service(tmp_path)
    svc.import_rule_set(copy.deepcopy(RULE_SET))
    with pytest.raises(PrecheckRuleSetError) as exc:
        svc.reject_modification(RULE_SET["id"], RULE_SET["version"])
    assert exc.value.status == 409 and exc.value.code == "frozen_version"
    with pytest.raises(PrecheckRuleSetError) as exc:
        svc.get_version(RULE_SET["id"], "9.9.9")
    assert exc.value.status == 404 and exc.value.code == "not_found"


def test_persistence_survives_reopen(tmp_path):
    first, _ = service(tmp_path)
    first.import_rule_set(copy.deepcopy(RULE_SET))
    svc = PrecheckRuleSetService(PrecheckRuleSetRepository(tmp_path / "precheck-rules.db"))
    read = svc.get_version(RULE_SET["id"], RULE_SET["version"])
    assert read["rule_set"] == RULE_SET
    assert read["active"] is True


def test_tampered_frozen_payload_is_rejected_on_read(tmp_path):
    svc, repo = service(tmp_path)
    svc.import_rule_set(copy.deepcopy(RULE_SET))
    changed = copy.deepcopy(RULE_SET)
    changed["title"] = "被篡改的标题"
    with sqlite3.connect(repo.path) as conn:
        conn.execute("UPDATE precheck_rule_sets SET payload=? WHERE id=? AND version=?",
                     (json.dumps(changed, ensure_ascii=False), RULE_SET["id"], RULE_SET["version"]))
    with pytest.raises(PrecheckRuleSetError) as exc:
        svc.get_version(RULE_SET["id"], RULE_SET["version"])
    assert exc.value.status == 500 and exc.value.code == "digest_mismatch"


def test_http_routes_import_list_read_activate_and_reject_edits(tmp_path):
    svc, _ = service(tmp_path)
    with client(svc) as c:
        imported = c.post(BASE, content=json.dumps(RULE_SET, ensure_ascii=False).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        assert imported.status_code == 201
        assert imported.json()["active"] is True
        listed = c.get(BASE)
        assert listed.status_code == 200
        assert listed.json()["active"] == {RULE_SET["id"]: RULE_SET["version"]}
        detail = c.get(f"{BASE}/{RULE_SET['id']}/versions/{RULE_SET['version']}")
        assert detail.status_code == 200
        assert detail.json()["rule_set"] == RULE_SET
        assert c.get(f"{BASE}/missing/versions/1").status_code == 404
        for method in ("put", "patch"):
            rejected = getattr(c, method)(f"{BASE}/{RULE_SET['id']}/versions/{RULE_SET['version']}",
                                          json={"title": "修改"})
            assert rejected.status_code == 409
            assert rejected.json()["code"] == "frozen_version"
        second = copy.deepcopy(RULE_SET)
        second["version"] = "2.0.1"
        assert c.post(BASE, content=json.dumps(second, ensure_ascii=False).encode("utf-8"),
                      headers={"Content-Type": "application/json"}).status_code == 201
        activated = c.post(f"{BASE}/{RULE_SET['id']}/versions/2.0.1/activate")
        assert activated.status_code == 200 and activated.json()["active"] is True
        assert c.get(BASE).json()["active"] == {RULE_SET["id"]: "2.0.1"}


def test_http_rejects_invalid_json_duplicates_and_oversize(tmp_path):
    svc, _ = service(tmp_path)
    with client(svc) as c:
        bad = c.post(BASE, content=b"{bad json", headers={"Content-Type": "application/json"})
        assert bad.status_code == 422 and bad.json()["code"] == "invalid_json"
        duplicate = c.post(BASE, content=b'{"id":"x","id":"y"}',
                           headers={"Content-Type": "application/json"})
        assert duplicate.status_code == 422
        assert duplicate.json()["detail"]["code"] == "duplicate_key"
        too_large = c.post(BASE, content=b"{" + b"a" * (512 * 1024),
                           headers={"Content-Type": "application/json"})
        assert too_large.status_code == 413
        assert too_large.json()["code"] == "invalid_json"
        invalid_rule = copy.deepcopy(RULE_SET)
        invalid_rule["coverage"].pop()
        rejected = c.post(BASE, content=json.dumps(invalid_rule, ensure_ascii=False).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        assert rejected.status_code == 422
        assert rejected.json()["code"] == "invalid_rule_set"
        assert rejected.json()["detail"]["code"] == "coverage_gap"
