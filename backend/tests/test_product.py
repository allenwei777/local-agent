"""Integrated API tests for knowledge citations, Agent records and session rename."""

import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.test_chat_api import FakeModel
from tests.test_knowledge import Embedding


class ToolModel(FakeModel):
    tool_count = 0

    async def tool_chat(self, messages, **kwargs):
        self.tool_count += 1
        if self.tool_count % 2 == 1:
            return {
                "content": "",
                "tool_calls": [
                    {"function": {"name": "calculator", "arguments": {"expression": "2+3"}}}
                ],
            }
        return {"content": "5"}


def test_conversation_scopes_attached_documents(tmp_path):
    s = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        lancedb_dir=tmp_path / "lance",
        llm_model="test:local",
    )
    app = create_app(s, ToolModel())
    with TestClient(app, base_url="http://127.0.0.1") as c:
        app.state.knowledge.embedding = Embedding()
        blue = c.post(
            "/api/documents", files={"file": ("blue.md", "蓝莓超时73秒。")}
        ).json()
        red = c.post(
            "/api/documents", files={"file": ("red.md", "苹果超时99秒。")}
        ).json()
        c.portal.call(app.state.knowledge.queue.join)

        def send(**kwargs):
            response = c.post(
                "/api/chats/stream",
                json={"message": "超时时间", "mode": "knowledge", **kwargs},
            )
            assert response.status_code == 200, response.text
            return [
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]

        frames = send(document_ids=[blue["document_id"]])
        key = frames[0]["conversation_id"]
        citations = next(f["citations"] for f in frames if f["type"] == "citation")
        assert {citation["document_id"] for citation in citations} == {blue["document_id"]}
        saved = c.get(f"/api/chats/{key}").json()["conversation"]
        assert saved["document_ids"] == [blue["document_id"]]
        assert [doc["document_id"] for doc in saved["documents"]] == [blue["document_id"]]

        follow_up = send(conversation_id=key)
        follow_citations = next(f["citations"] for f in follow_up if f["type"] == "citation")
        assert {citation["document_id"] for citation in follow_citations} == {
            blue["document_id"]
        }

        cleared = send(conversation_id=key, document_ids=[])
        assert any(
            citation["document_id"] == red["document_id"]
            for frame in cleared
            if frame["type"] == "citation"
            for citation in frame["citations"]
        )
        assert c.get(f"/api/chats/{key}").json()["conversation"]["document_ids"] == []
        missing = c.post(
            "/api/chats/stream",
            json={"message": "超时时间", "mode": "knowledge", "document_ids": ["missing"]},
        )
        assert missing.status_code == 404


def test_batch_import_and_paged_preview(tmp_path):
    s = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        lancedb_dir=tmp_path / "lance",
        llm_model="test:local",
    )
    app = create_app(s, ToolModel())
    with TestClient(app, base_url="http://127.0.0.1") as c:
        app.state.knowledge.embedding = Embedding()
        uploaded = c.post(
            "/api/documents/batch",
            files=[
                ("files", ("001_周紀.md", "周紀正文")),
                ("files", ("002_秦紀.md", "秦紀正文")),
            ],
            data={"merge": "true", "title": "测试书"},
        )
        assert uploaded.status_code == 200
        document = uploaded.json()["documents"][0]
        assert document["segment_count"] == 2 and document["title"] == "测试书"
        key = document["document_id"]
        c.portal.call(app.state.knowledge.queue.join)
        page = c.get(f"/api/documents/{key}?offset=0&limit=1").json()
        assert page["chunk_total"] >= 1 and len(page["chunks"]) == 1
        assert "content" not in page
        chunk_id = page["chunks"][0]["chunk_id"]
        window = c.get(f"/api/documents/{key}/chunks/{chunk_id}")
        assert window.status_code == 200
        assert window.json()["target_chunk_id"] == chunk_id
        assert c.get(f"/api/documents/{key}/chunks/nope").status_code == 404
        renamed = c.patch(f"/api/documents/{key}", json={"title": "重命名后的书"})
        assert renamed.status_code == 200 and renamed.json()["title"] == "重命名后的书"
        assert any(
            doc["document_id"] == key and doc["title"] == "重命名后的书"
            for doc in c.get("/api/documents").json()["documents"]
        )
        assert c.patch(f"/api/documents/{key}", json={"title": "   "}).status_code == 400
        assert c.delete(f"/api/documents/{key}").status_code == 200


def test_end_to_end_mock(tmp_path):
    s = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        lancedb_dir=tmp_path / "lance",
        llm_model="test:local",
    )
    app = create_app(s, ToolModel())
    with TestClient(app, base_url="http://127.0.0.1") as c:
        app.state.knowledge.embedding = Embedding()
        uploaded = c.post("/api/documents", files={"file": ("test.md", "# 参数\n蓝莓超时73秒。")})
        assert uploaded.status_code == 200
        key = uploaded.json()["document_id"]
        c.portal.call(app.state.knowledge.queue.join)
        result = c.post("/api/chats/stream", json={"message": "蓝莓超时", "mode": "knowledge"})
        assert result.status_code == 200
        frames = [
            json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")
        ]
        assert any(f["type"] == "citation" for f in frames)
        conversation = frames[0]["conversation_id"]
        assert c.get("/api/chats/" + conversation).json()["messages"][-1]["citations"]
        assert (
            c.patch("/api/chats/" + conversation, json={"title": "新标题"}).json()["title"]
            == "新标题"
        )
        assert c.patch("/api/chats/" + conversation, json={"title": " "}).status_code == 422
        result = c.post("/api/chats/stream", json={"message": "2+3", "mode": "agent"})
        frames = [
            json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")
        ]
        run = frames[0]["run_id"]
        assert c.get("/api/runs/" + run).json()["status"] == "complete"
        assert c.get("/api/runs/" + run).json()["events"][1]["data"]["tool"] == "calculator"
        assert any(item["run_id"] == run for item in c.get("/api/runs").json()["runs"])
        chat_key = frames[0]["conversation_id"]
        assert c.delete("/api/chats/" + chat_key).status_code == 200
        assert c.get("/api/runs/" + run).status_code == 404
        assert (
            c.post("/api/chats/stream", json={"message": "x", "temperature": 5}).status_code == 422
        )
        assert c.get("/api/unknown").status_code == 404
        assert c.get("/api/documents/../../etc/passwd").status_code == 404
        assert c.delete("/api/documents/" + key).status_code == 200
        assert c.post("/api/knowledge/search", json={"query": "蓝莓"}).json()["chunks"] == []
