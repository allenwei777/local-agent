import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.precheck_material_service import (
    MAX_BLOCK_CHARS,
    PrecheckMaterialError,
    PrecheckMaterialService,
    build_blocks,
)
from app.routes.precheck_materials import make_router
from app.store.precheck_materials import PrecheckMaterialRepository

BASE = "/api/precheck/materials"


def service(tmp_path, **settings_overrides):
    settings = Settings(_env_file=None, **settings_overrides)
    repo = PrecheckMaterialRepository(tmp_path / "precheck-materials.db")
    return PrecheckMaterialService(repo, settings), repo


def test_blocks_keep_line_ranges_pages_and_char_bound() -> None:
    long_line = "长" * (MAX_BLOCK_CHARS + 50)
    text = "# 第 1 页\n申请人：小林\n\n手机号：13800000001\n" + long_line
    blocks = build_blocks("F1", text)
    assert blocks[0]["block_id"] == "F1:B1"
    assert blocks[0]["page"] == 1
    lines = text.splitlines()
    for block in blocks:
        assert block["file_id"] == "F1"
        assert 1 <= block["start_line"] <= block["end_line"] <= len(lines)
        assert "\n".join(lines[block["start_line"] - 1:block["end_line"]]) == block["text"]
        # Single source lines are never split mid-line; the limit is enforced across lines.
        if block["end_line"] > block["start_line"]:
            assert len(block["text"]) <= MAX_BLOCK_CHARS
    assert "申请人：小林" in blocks[0]["text"]
    assert any("手机号：13800000001" in block["text"] for block in blocks)


def test_upload_multi_file_is_locatable_persistent_and_deduped(tmp_path) -> None:
    svc, _ = service(tmp_path)
    material = svc.upload_material([
        ("application.md", "申请人：小林\n联系人邮箱：xiaolin@example.com\n".encode("utf-8")),
        ("extra.txt", "手机号：13800000001\n年龄：20\n".encode("utf-8")),
    ])
    assert len(material["files"]) == 2 and len(material["blocks"]) == 2
    assert material["files"][0]["file_id"] == "F1"
    assert material["files"][1]["file_id"] == "F2"
    assert material["total_chars"] == sum(item["char_count"] for item in material["files"])
    for block in material["blocks"]:
        file_item = next(item for item in material["files"] if item["file_id"] == block["file_id"])
        lines = file_item["text"].splitlines()
        assert "\n".join(lines[block["start_line"] - 1:block["end_line"]]) == block["text"]
    again = svc.upload_material([
        ("application.md", "申请人：小林\n联系人邮箱：xiaolin@example.com\n".encode("utf-8")),
        ("extra.txt", "手机号：13800000001\n年龄：20\n".encode("utf-8")),
    ])
    assert again["material_id"] == material["material_id"]
    assert len(svc.list_materials()["materials"]) == 1

    reopened = PrecheckMaterialService(PrecheckMaterialRepository(tmp_path / "precheck-materials.db"))
    assert reopened.get_material(material["material_id"]) == material
    assert reopened.list_materials()["materials"][0]["material_id"] == material["material_id"]


def test_upload_rejects_bad_inputs_with_actionable_codes(tmp_path) -> None:
    svc, _ = service(tmp_path)
    with pytest.raises(PrecheckMaterialError) as exc:
        svc.upload_material([])
    assert exc.value.status == 422 and exc.value.code == "no_files"
    with pytest.raises(PrecheckMaterialError) as exc:
        svc.upload_material([(f"f{i}.txt", b"a") for i in range(6)])
    assert exc.value.status == 422 and exc.value.code == "too_many_files"
    with pytest.raises(PrecheckMaterialError) as exc:
        svc.upload_material([("empty.txt", b"")])
    assert exc.value.status == 400 and exc.value.code == "empty_file"
    with pytest.raises(PrecheckMaterialError) as exc:
        svc.upload_material([("bad.exe", b"hello")])
    assert exc.value.status == 400 and exc.value.code == "invalid_file"
    with pytest.raises(PrecheckMaterialError) as exc:
        svc.upload_material([("long.txt", ("a" * 48001).encode("utf-8"))])
    assert exc.value.status == 422 and exc.value.code == "file_too_long"
    assert svc.list_materials()["materials"] == []
    small, _ = service(tmp_path / "small", max_document_bytes=1024)
    with pytest.raises(PrecheckMaterialError) as exc:
        small.upload_material([("big.txt", b"a" * 1025)])
    assert exc.value.status == 413 and exc.value.code == "file_too_large"


def test_http_upload_list_get_and_errors(tmp_path) -> None:
    svc, _ = service(tmp_path)
    app = FastAPI()
    app.include_router(make_router(lambda: svc))
    with TestClient(app) as c:
        uploaded = c.post(BASE, files=[
            ("files", ("application.md", "申请人：小林\n手机号：13800000001\n".encode("utf-8"), "text/markdown")),
        ])
        assert uploaded.status_code == 201
        body = uploaded.json()
        assert body["files"][0]["name"] == "application.md"
        assert body["blocks"][0]["start_line"] == 1
        listed = c.get(BASE)
        assert listed.status_code == 200
        assert listed.json()["materials"][0]["material_id"] == body["material_id"]
        detail = c.get(f"{BASE}/{body['material_id']}")
        assert detail.status_code == 200 and detail.json()["material_id"] == body["material_id"]
        assert c.get(f"{BASE}/missing").status_code == 404
        bad = c.post(BASE, files=[("files", ("bad.exe", b"hello", "application/octet-stream"))])
        assert bad.status_code == 400 and bad.json()["code"] == "invalid_file"
        empty = c.post(BASE, files=[("files", ("empty.txt", b"", "text/plain"))])
        assert empty.status_code == 400 and empty.json()["code"] == "empty_file"
