"""Automatic work-mode routing regressions."""

import json

import pytest
from fastapi.testclient import TestClient

from app.auto_mode import route_mode
from app.config import Settings
from app.main import create_app


@pytest.mark.parametrize(
    ("text", "kwargs", "expected"),
    [
        ("你好", {}, "chat"),
        ("2026-12-22 上海天气怎么样", {}, "chat"),
        ("堆栈内存泄漏怎么排查", {}, "chat"),
        ("帮忙写一段排序代码", {"has_ready_documents": True}, "chat"),
        ("总结一下这份文档", {"has_ready_documents": False}, "chat"),
        ("总结一下这份文档", {"has_ready_documents": True}, "knowledge"),
        ("根据资料回答这个问题", {"has_ready_documents": True}, "knowledge"),
        ("你好", {"has_scope_documents": True}, "chat"),
        ("还有什么要注意的", {"has_scope_documents": True}, "knowledge"),
        ("帮我算一下 128*256", {"has_scope_documents": True}, "agent"),
        ("1+1等于几", {}, "agent"),
        ("查一下本机内存占用", {}, "agent"),
        ("检查端口 8000 是否被占用", {}, "agent"),
        ("调用工具帮我查知识库", {"has_ready_documents": True}, "agent"),
        ("总结一下这份文档", {"requested": "chat", "has_ready_documents": True}, "chat"),
        ("你好", {"use_knowledge_base": True}, "knowledge"),
        ("这张图里是什么", {"has_images": True, "has_scope_documents": True}, "chat"),
        ("根据文档解释这张图", {"has_images": True, "has_ready_documents": True}, "knowledge"),
    ],
)
def test_route_mode(text, kwargs, expected):
    assert route_mode(text, **kwargs) == expected


def test_auto_mode_meta_and_tool_route(tmp_path):
    class ToolModel:
        def __init__(self):
            self.calls = 0
            self.last_kwargs = None

        async def list_models(self):
            return [{"name": "test:local", "size": 1}]

        async def validate_model(self, name):
            return None

        async def achat(self, messages, **kwargs):
            self.last_kwargs = kwargs
            yield "普通回答"

        async def tool_chat(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": "calculator", "arguments": {"expression": "128*256"}}}
                    ],
                }
            assert "32768" in messages[-1]["content"]
            return {"role": "assistant", "content": "结果是 32768"}

    settings = Settings(_env_file=None, db_path=tmp_path / "c.db", data_dir=tmp_path,
                        lancedb_dir=tmp_path / "l", llm_model="test:local")
    model = ToolModel()
    app = create_app(settings, model)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        plain = client.post("/api/chats/stream", json={
            "message": "你好", "model": "test:local", "reasoning_effort": "high",
        })
        frames = [json.loads(f[6:]) for f in plain.text.strip().split("\n\n")]
        assert frames[0]["type"] == "meta" and frames[0]["mode"] == "chat"
        assert model.last_kwargs["reasoning"] is True

        calc = client.post("/api/chats/stream", json={
            "message": "帮我算一下 128*256", "model": "test:local", "reasoning_effort": "high",
        })
        assert calc.status_code == 200, calc.text
        frames = [json.loads(f[6:]) for f in calc.text.strip().split("\n\n")]
        assert frames[0]["mode"] == "agent"
        assert any(f["type"] == "step" for f in frames)
        assert "32768" in "".join(f.get("content") or "" for f in frames if f["type"] == "token")


def test_auto_mode_probes_knowledge_and_falls_back(tmp_path):
    class ProbeEmbedding:
        async def aembed(self, texts):
            return [[1.0, 0.0] if ("蓝莓" in text or "超时" in text) else [0.0, 1.0] for text in texts]

    class ProbeModel:
        def __init__(self):
            self.last_messages = []

        async def list_models(self):
            return [{"name": "test:local", "size": 1}]

        async def validate_model(self, name):
            return None

        async def achat(self, messages, **kwargs):
            self.last_messages = messages
            yield "回答"

    settings = Settings(
        _env_file=None, db_path=tmp_path / "c.db", data_dir=tmp_path,
        lancedb_dir=tmp_path / "l", llm_model="test:local",
    )
    model = ProbeModel()
    app = create_app(settings, model)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        app.state.knowledge.embedding = ProbeEmbedding()
        uploaded = client.post("/api/documents", files={"file": ("blue.md", "蓝莓超时73秒。")})
        assert uploaded.status_code == 200, uploaded.text
        client.portal.call(app.state.knowledge.queue.join)

        def send(message):
            response = client.post("/api/chats/stream", json={"message": message, "model": "test:local"})
            assert response.status_code == 200, response.text
            return [json.loads(f[6:]) for f in response.text.strip().split("\n\n")]

        grounded = send("超时多少")
        assert grounded[0]["type"] == "meta" and grounded[0]["mode"] == "knowledge"
        assert any(f["type"] == "citation" for f in grounded)
        assert any("73秒" in str(message.content) for message in model.last_messages)

        unrelated = send("帮我写一段排序代码")
        assert unrelated[0]["mode"] == "chat"
        assert not any(f["type"] == "citation" for f in unrelated)
