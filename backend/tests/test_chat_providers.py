"""Offline contract tests for local BYOK settings, including invalid requests."""

import asyncio
import json
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from app.chat_providers import ProviderWrite, normalize_base_url
from app.config import Settings
from app.main import create_app
from app.provider_probe import provider_client

URL = "/api/chat/providers"
ORIGIN = "http://127.0.0.1:8000"
SECRET = "sentinel-test-credential-42"
CUSTOM = {
    "display_name": "我的网关",
    "preset": "custom",
    "base_url": "https://gateway.example.com/team/llm/v1/",
    "models": ["shared-name", "org/chat-model"],
    "enabled": True,
}


class LocalOnly:
    async def list_models(self):
        return [{"name": "shared-name"}]

    async def validate_model(self, name):
        pytest.fail("Chat should be rejected before model validation")


@pytest.fixture
def app(tmp_path, monkeypatch):
    def deny_network(*args, **kwargs):
        pytest.fail("Unexpected outgoing request or DNS lookup")

    monkeypatch.setattr(httpx.AsyncClient, "send", deny_network)
    monkeypatch.setattr(socket, "getaddrinfo", deny_network)
    monkeypatch.setattr("app.main.platform_credential_store", lambda: None)
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        lancedb_dir=tmp_path / "lance",
        backend_port=8000,
        llm_model="shared-name",
    )
    return create_app(settings, LocalOnly())


@pytest.fixture
def client(app):
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as session:
        yield session


def add(client, profile=CUSTOM, secret=SECRET):
    response = client.post(URL, json={"profile": profile, "api_key": secret})
    assert response.status_code == 201, response.text
    assert secret not in response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_catalog_is_offline_and_separate_from_installed_models(client):
    assert client.get(URL).json() == {
        "default_provider": "ollama",
        "device_key_store": None,
        "external_providers": [],
    }
    local = client.get("/api/models").json()
    first = add(
        client, {"display_name": "硅基流动", "preset": "siliconflow", "models": ["shared-name"]}
    )
    assert first["profile"]["base_url"] == "https://api.siliconflow.cn/v1"
    assert first["status"] == "disabled"
    second = add(client, secret="another-secret")
    assert second["status"] == "configured"
    assert second["profile"]["base_url"] == CUSTOM["base_url"].rstrip("/")
    assert first["provider_id"] != second["provider_id"]
    catalog = client.get(URL)
    assert SECRET not in catalog.text and "another-secret" not in catalog.text
    assert catalog.json()["external_providers"] == [first, second]
    assert client.get("/api/models").json() == local
    for key in (first["provider_id"], second["provider_id"], "unknown"):
        response = client.post(
            "/api/chats/stream",
            json={"provider_id": key, "model": "shared-name", "message": "test"},
        )
        assert response.status_code == 422
    assert client.get("/api/chats").json()["conversations"] == []


def test_only_public_fields_survive_restart(app, tmp_path):
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as session:
        original = add(session)
        assert original["has_api_key"] and original["credential_storage"] == "memory"
        providers = app.state.chat_providers
        assert providers._keys[original["provider_id"]].get_secret_value() == SECRET
        for path in tmp_path.glob("test.db*"):
            assert SECRET.encode() not in path.read_bytes()
    assert not providers._keys
    with TestClient(app, base_url=ORIGIN) as session:
        assert session.get(URL).json()["external_providers"] == [
            {**original, "status": "missing_key", "has_api_key": False}
        ]


def test_key_binding_revision_and_delete(client, app):
    first = add(client)
    other = add(client, secret="second")
    key = first["provider_id"]
    resource = f"{URL}/{key}"
    keys = app.state.chat_providers._keys

    def update(revision, profile, **fields):
        return client.put(
            resource, params={"expected_revision": revision}, json={"profile": profile, **fields}
        )

    renamed = update(1, {**CUSTOM, "display_name": "新名称"}).json()
    assert renamed["revision"] == 2 and renamed["has_api_key"]
    assert update(1, CUSTOM, api_key="stale").status_code == 409
    assert keys[key].get_secret_value() == SECRET
    changed = update(2, {**CUSTOM, "base_url": "https://gateway.example.com/other/v1"})
    assert changed.json()["status"] == "missing_key" and key not in keys
    assert update(3, CUSTOM, api_key="rotated").json()["has_api_key"]
    assert keys[key].get_secret_value() == "rotated"
    assert update(4, CUSTOM, api_key=None).json()["status"] == "missing_key"
    assert update(5, CUSTOM, api_key="discard").json()["has_api_key"]
    assert client.delete(resource, params={"expected_revision": 5}).status_code == 409
    assert client.delete(resource, params={"expected_revision": 6}).status_code == 204
    assert key not in keys and keys[other["provider_id"]].get_secret_value() == "second"
    assert update(6, CUSTOM).status_code == 404
    assert client.get(URL).json()["external_providers"] == [other]


def test_write_requires_workbench_origin(app):
    with TestClient(app, base_url=ORIGIN) as session:
        for headers in ({}, {"Origin": "https://example.com"}, {"Origin": "null"}):
            response = session.post(
                URL, headers=headers, json={"profile": CUSTOM, "api_key": SECRET}
            )
            assert response.status_code == 403 and SECRET not in response.text
        assert session.get(URL).json()["external_providers"] == []


def test_validation_never_echoes_credentials(client, caplog):
    assert SECRET not in repr(ProviderWrite(profile=CUSTOM, api_key=SECRET))
    for profile in [
        {**CUSTOM, "base_url": f"https://{SECRET}@gateway.example.com"},
        {**CUSTOM, "preset": "siliconflow"},
        {**CUSTOM, "models": [" "]},
        {**CUSTOM, "models": ["a", " a "]},
        {**CUSTOM, "enabled": "true"},
        {**CUSTOM, "api_key": SECRET},
        {**CUSTOM, "headers": {"Authorization": SECRET}},
    ]:
        response = client.post(URL, json={"profile": profile, "api_key": SECRET})
        assert response.status_code == 422 and SECRET not in response.text
    for invalid in (SECRET + "\n", "", {"bad": SECRET}):
        response = client.post(URL, json={"profile": CUSTOM, "api_key": invalid})
        assert response.status_code == 422 and SECRET not in response.text
    malformed = client.post(
        URL, content='{"api_key":"' + SECRET, headers={"Content-Type": "application/json"}
    )
    assert malformed.status_code == 422 and SECRET not in malformed.text
    assert SECRET not in caplog.text
    assert client.get(URL).json()["external_providers"] == []


@pytest.mark.parametrize(
    "url",
    [
        "http://gateway.example.com/v1",
        "http://localhost.example.com",
        "http://127.0.0.1@evil.example",
        "ftp://localhost",
        "https://",
        "https://host:65536",
        "https://host:0",
        "https://host:abc",
        "https://host/../v1",
        "https://host/%2e%2e",
        "https://host/?token=a",
        "https://host/#ref",
        "https://host\\@example.com",
        "https://host/v1/chat/completions/",
        "https://ho st/v1",
    ],
)
def test_reject_invalid_addresses(url):
    with pytest.raises(ValueError):
        normalize_base_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:9000/v1",
        "http://[::1]:9000/v1",
        "http://localhost/v1",
        "https://example.com/custom-prefix/llm/v1",
    ],
)
def test_preserve_prefix(url):
    assert normalize_base_url(url + "/") == url


def test_explicit_checks_only_for_current_saved_settings(client, monkeypatch):
    calls = []

    async def fake_probe(url, secret, model, *, progress=None):
        calls.append((url, secret.get_secret_value(), model))
        return {"models": ["shared-name"]} if model is None else {"ok": True}

    monkeypatch.setattr("app.chat_providers.probe", fake_probe)
    row = add(client, {**CUSTOM, "models": []})
    resource = f"{URL}/{row['provider_id']}"
    check = resource + "/check"
    assert client.get(URL).status_code == 200
    for extra in [
        {"base_url": "https://example.com"},
        {"messages": []},
        {"api_key": SECRET},
        {"model": "not-saved"},
        {"expected_revision": 2},
    ]:
        r = client.post(check, json={"expected_revision": 1, **extra})
        assert r.status_code in {409, 422} and SECRET not in r.text
    assert (
        client.post(
            check, headers={"Origin": "https://example.com"}, json={"expected_revision": 1}
        ).status_code
        == 403
    )
    assert not calls
    assert client.post(check, json={"expected_revision": 1}).json() == {"models": ["shared-name"]}
    assert (
        client.put(resource + "?expected_revision=1", json={"profile": CUSTOM}).status_code == 200
    )
    assert client.post(check, json={"expected_revision": 2, "model": "shared-name"}).json() == {
        "ok": True
    }
    for rev, change in [
        (2, {"profile": {**CUSTOM, "enabled": False}}),
        (3, {"profile": CUSTOM, "api_key": None}),
    ]:
        assert client.put(resource + f"?expected_revision={rev}", json=change).status_code == 200
        assert client.post(check, json={"expected_revision": rev + 1}).status_code == 422
    assert calls == [(CUSTOM["base_url"].rstrip("/"), SECRET, m) for m in [None, "shared-name"]]
    assert client.get("/api/chats").json()["conversations"] == []


def test_check_progress(client, monkeypatch):
    async def fake_probe(url, secret, model, *, progress):
        progress("headers")
        progress("content")
        return {"ok": True}

    monkeypatch.setattr("app.chat_providers.probe", fake_probe)
    row = add(client, CUSTOM)
    path = f"{URL}/{row['provider_id']}/check"
    headers = {"Accept": "application/x-ndjson"}
    for rev, stages in [(1, ["headers", "content", "done"]), (2, ["error"])]:
        result = client.post(
            path, headers=headers, json={"expected_revision": rev, "model": "shared-name"}
        )
        assert SECRET not in result.text
        events = [json.loads(line) for line in result.iter_lines()]
        assert [e["stage"] for e in events] == stages
        assert all(e["ms"] >= 0 for e in events)


async def test_close_progress_cancels_upstream():
    from app.routes.chat_providers import CheckRequest, check_events

    stopped = asyncio.Event()

    class Service:
        async def check(self, key, revision, model, *, progress):
            progress("headers")
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

    stream = check_events(Service(), "demo", CheckRequest(expected_revision=1))
    assert json.loads(await anext(stream))["stage"] == "headers"
    await stream.aclose()
    assert stopped.is_set()


real_send = httpx.AsyncClient.send


def test_online_chat_sends_only_current_text_and_preserves_binding(client, app, monkeypatch):
    sent = []

    def reply(request):
        assert str(request.url) == CUSTOM["base_url"] + "chat/completions"
        assert request.headers["Authorization"] == "Bearer " + SECRET
        sent.append(json.loads(request.content))
        chunks = [
            {"delta": {"role": "assistant"}},
            {"delta": {"content": "答复 " + SECRET[:9]}},
            {"delta": {"content": SECRET[9:]}, "finish_reason": "stop"},
        ]
        text = "".join("data: " + json.dumps({"choices": [c]}) + "\n\n" for c in chunks)
        return httpx.Response(200, text=text + "data: [DONE]\n\n")

    monkeypatch.setattr(httpx.AsyncClient, "send", real_send)
    monkeypatch.setattr(
        "app.online_chat.provider_client",
        lambda key, read: provider_client(key, read, httpx.MockTransport(reply)),
    )
    row = add(client)
    resource = f"{URL}/{row['provider_id']}"
    path = resource + "/stream"
    body = {
        "expected_revision": 1,
        "model": "shared-name",
        "message": "第一轮",
        "confirmed": True,
    }
    local_id = app.state.chat_repo.create_conversation("本地私有记录")

    def reject(changes, status):
        assert client.post(path, json={**body, **changes}).status_code == status

    for field in ("document_ids", "image_ids", "project_id", "history", "tools", "use_memory"):
        reject({field: ["private"]}, 422)
    reject({"confirmed": False}, 422)
    reject({"confirmed": 1}, 422)
    reject({"conversation_id": local_id}, 409)
    assert (
        client.post(path, headers={"Origin": "https://example.com"}, json=body).status_code == 403
    )
    assert not sent

    def read_turn(response):
        assert response.status_code == 200 and SECRET not in response.text
        events = [
            json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")
        ]
        assert events[0]["type"] == "meta"
        assert events[-1]["type"] == "done", events[-1]
        return events[0]["conversation_id"]

    key = read_turn(client.post(path, json=body))
    next_turn = {**body, "conversation_id": key, "message": "第二轮"}
    assert read_turn(client.post(path, json=next_turn)) == key
    assert sent == [
        {
            "model": "shared-name",
            "stream": True,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": message}],
        }
        for message in ("第一轮", "第二轮")
    ]
    history = client.get(f"/api/chats/{key}")
    assert SECRET not in history.text
    data = history.json()
    assert data["conversation"]["online_target"] == {
        "provider_id": row["provider_id"],
        "revision": 1,
        "model": "shared-name",
    }
    assert [(m["role"], m["content"]) for m in data["messages"]] == [
        ("user", "第一轮"),
        ("assistant", "答复 [已隐藏凭据]"),
        ("user", "第二轮"),
        ("assistant", "答复 [已隐藏凭据]"),
    ]
    assert (
        client.post("/api/chats/stream", json={"conversation_id": key, "message": "x"}).status_code
        == 409
    )
    assert (
        client.put(resource + "?expected_revision=1", json={"profile": CUSTOM}).status_code == 200
    )
    reject({"conversation_id": key}, 409)
    reject({"conversation_id": key, "expected_revision": 2}, 409)
    assert len(sent) == 2


def test_online_failure_has_no_fallback_and_releases_lock(client, app, monkeypatch):
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(429, text="private upstream payload")

    monkeypatch.setattr(httpx.AsyncClient, "send", real_send)
    monkeypatch.setattr(
        "app.online_chat.provider_client",
        lambda key, read: provider_client(key, read, httpx.MockTransport(reply)),
    )
    row = add(client)
    response = client.post(
        f"{URL}/{row['provider_id']}/stream",
        json={
            "expected_revision": 1,
            "model": "shared-name",
            "message": "hello",
            "confirmed": True,
        },
    )
    assert "服务限流" in response.text
    assert "private upstream payload" not in response.text
    assert len(calls) == 1
    assert not app.state.chat_lock.locked()
    key = app.state.chat_repo.list_all()[0]["conversation_id"]
    assert app.state.chat_repo.messages(key)[-1]["status"] == "error"


def test_credential_update_keeps_conversation_binding_and_never_calls_upstream(client, app):
    original = add(client)
    key = original["provider_id"]
    target = {"provider_id": key, "revision": original["revision"], "model": "shared-name"}
    conversation_id = app.state.chat_repo.create_conversation("已保存的对话", online_target=target)
    path = f"{URL}/{key}/credential"
    synthetic_replacement = "another-test-credential"

    for revision, data, status in [
        (2, {"api_key": synthetic_replacement}, 409),
        (1, {"api_key": synthetic_replacement, "base_url": "https://example.com"}, 422),
        (1, {"api_key": synthetic_replacement + " "}, 422),
    ]:
        response = client.put(path, params={"expected_revision": revision}, json=data)
        assert response.status_code == status
        assert synthetic_replacement not in response.text

    assert (
        client.put(
            path,
            params={"expected_revision": 1},
            json={"api_key": synthetic_replacement},
            headers={"Origin": "https://example.com"},
        ).status_code
        == 403
    )

    for credential, status in [(None, "missing_key"), (synthetic_replacement, "configured")]:
        response = client.put(path, params={"expected_revision": 1}, json={"api_key": credential})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert synthetic_replacement not in response.text
        assert response.json()["status"] == status
        assert response.json()["revision"] == 1
        restored = client.get("/api/chats/" + conversation_id).json()
        assert restored["conversation"]["online_target"] == target
    assert app.state.chat_providers.resolve(key, 1, "shared-name")[1].get_secret_value() == (
        synthetic_replacement
    )


def test_restart_can_load_address_bound_launch_credentials(app, tmp_path, monkeypatch):
    from pydantic import SecretStr

    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as session:
        matches = add(session)
        wrong_address = add(session)
        local_settings = app.state.settings

    launch_secret = "launch-synthetic-only"
    data = {
        matches["provider_id"]: {
            "base_url": matches["profile"]["base_url"],
            "api_key": launch_secret,
        },
        wrong_address["provider_id"]: {
            "base_url": "https://another-gateway.example.com/v1",
            "api_key": launch_secret,
        },
    }
    monkeypatch.setenv("LOCAL_AGENT_PROVIDER_CREDENTIALS", json.dumps(data))
    config = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=local_settings.db_path,
        lancedb_dir=local_settings.lancedb_dir,
        backend_port=8000,
    )
    assert isinstance(config.local_agent_provider_credentials, SecretStr)
    assert "local_agent_provider_credentials" not in config.model_dump()
    restarted = create_app(config, LocalOnly())
    with TestClient(restarted, base_url=ORIGIN, headers={"Origin": ORIGIN}) as session:
        result = session.get(URL)
        assert launch_secret not in result.text
        matched, mismatch = result.json()["external_providers"]
        assert matched["credential_storage"] == "launch" and matched["status"] == "configured"
        assert mismatch["credential_storage"] == "memory" and mismatch["status"] == "missing_key"
        assert (
            restarted.state.chat_providers.resolve(matches["provider_id"], 1, "shared-name")[
                1
            ].get_secret_value()
            == launch_secret
        )
        for path in tmp_path.glob("test.db*"):
            assert launch_secret.encode() not in path.read_bytes()


def sse_frame(delta, finish_reason=None):
    return (
        "data: "
        + json.dumps(
            {"choices": [{"delta": delta, "finish_reason": finish_reason}]}, ensure_ascii=False
        )
        + "\n\n"
    )


@pytest.mark.parametrize(
    "preset,upstream_status,frames,expected",
    [
        (
            "siliconflow",
            200,
            sse_frame({"reasoning_content": "synthetic thinking"})
            + sse_frame({"content": "合成回复"})
            + sse_frame({}, "stop")
            + 'data: {"choices":[],"usage":{"total_tokens":3}}\n\n'
            + "data: [DONE]\n\n",
            ("complete", "合成回复", None),
        ),
        (
            "custom",
            200,
            sse_frame({"content": "部分内容"}) + sse_frame({}, "length") + "data: [DONE]\n\n",
            ("error", "部分内容", "达到输出上限"),
        ),
        (
            "custom",
            200,
            sse_frame({"content": "部分内容"}) + sse_frame({}, "stop"),
            ("error", "部分内容", "未返回完整"),
        ),
        (
            "custom",
            200,
            sse_frame({"tool_calls": [{"id": "synthetic", "function": {"name": "sample"}}]}),
            ("error", "", "仅支持纯文本"),
        ),
        ("custom", 307, "synthetic upstream body", ("error", "", "HTTP 307")),
        ("siliconflow", 401, "synthetic upstream body", ("error", "", "密钥无效")),
    ],
)
def test_online_gateway_compatibility(
    client, app, monkeypatch, preset, upstream_status, frames, expected
):
    profile = {**CUSTOM, "preset": preset}
    if preset == "siliconflow":
        profile["base_url"] = "https://api.siliconflow.cn/v1"
    provider = add(client, profile)
    upstream_requests = []

    class Fragments(httpx.AsyncByteStream):
        async def __aiter__(self):
            for byte in frames.encode():
                yield bytes([byte])

    def respond(req):
        upstream_requests.append(req)
        return httpx.Response(
            upstream_status,
            stream=Fragments(),
            headers={"Location": "https://other.example.com/redirect"},
        )

    def unexpected_context(*args, **kwargs):
        pytest.fail("The online route must not access local context sources")

    for target, name in [
        (app.state.chat_repo, "history"),
        (app.state.memories, "conversation_project"),
        (app.state.knowledge.repo, "get"),
        (app.state.chat_image_store, "read_base64"),
    ]:
        monkeypatch.setattr(target, name, unexpected_context)
    monkeypatch.setattr(httpx.AsyncClient, "send", real_send)
    monkeypatch.setattr(
        "app.online_chat.provider_client",
        lambda key, read: provider_client(key, read, httpx.MockTransport(respond)),
    )
    reply = client.post(
        f"{URL}/{provider['provider_id']}/stream",
        json={
            "expected_revision": 1,
            "model": "shared-name",
            "message": "合成问题",
            "confirmed": True,
        },
    )
    assert reply.status_code == 200
    assert len(upstream_requests) == 1
    assert str(upstream_requests[0].url) == profile["base_url"].rstrip("/") + "/chat/completions"
    assert json.loads(upstream_requests[0].content) == {
        "model": "shared-name",
        "messages": [{"role": "user", "content": "合成问题"}],
        "stream": True,
        "max_tokens": 4096,
    }
    assert all(
        s not in reply.text for s in (SECRET, "synthetic thinking", "synthetic upstream body")
    )
    conversation = app.state.chat_repo.list_all()[0]
    result = app.state.chat_repo.messages(conversation["conversation_id"])[-1]
    status, content, detail = expected
    assert (result["status"], result["content"]) == (status, content)
    if detail:
        assert detail in result["error"]
    assert not app.state.chat_lock.locked()


def test_online_model_switch_retains_only_explicitly_allowed_history(client, app, monkeypatch):
    first = add(client)
    other = add(client, secret="other-synthetic-key")
    path = f"{URL}/{first['provider_id']}/stream"
    sent = []

    def respond(req):
        data = json.loads(req.content)
        sent.append(data)
        if data["messages"][-1]["content"] == "失败的问题":
            return httpx.Response(200, text=sse_frame({"content": "失败的半句"}))
        answer = "回答：" + data["messages"][-1]["content"]
        return httpx.Response(200, text=sse_frame({"content": answer}, "stop") + "data: [DONE]\n\n")

    monkeypatch.setattr(httpx.AsyncClient, "send", real_send)
    monkeypatch.setattr(
        "app.online_chat.provider_client",
        lambda key, read: provider_client(key, read, httpx.MockTransport(respond)),
    )
    body = {"expected_revision": 1, "confirmed": True}

    def send(model, message, **options):
        return client.post(path, json={**body, "model": model, "message": message, **options})

    response = send("shared-name", "第一问")
    key = json.loads(response.text.splitlines()[0][6:])["conversation_id"]
    assert '"type": "done"' in response.text
    assert '"type": "done"' in send("org/chat-model", "第二问", conversation_id=key).text
    assert (
        '"type": "error"'
        in send("org/chat-model", "失败的问题", conversation_id=key, include_history=True).text
    )
    assert (
        '"type": "done"'
        in send("shared-name", "第三问", conversation_id=key, include_history=True).text
    )
    assert sent[-1]["model"] == "shared-name"
    assert sent[1]["model"] == "org/chat-model"
    assert sent[1]["messages"] == [{"role": "user", "content": "第二问"}]
    assert sent[3]["messages"] == [
        {"role": "user", "content": "第一问"},
        {"role": "assistant", "content": "回答：第一问"},
        {"role": "user", "content": "第二问"},
        {"role": "assistant", "content": "回答：第二问"},
        {"role": "user", "content": "第三问"},
    ]

    cross = client.post(
        f"{URL}/{other['provider_id']}/stream",
        json={
            **body,
            "model": "shared-name",
            "message": "不会发送",
            "conversation_id": key,
            "include_history": True,
        },
    )
    assert cross.status_code == 409 and len(sent) == 4
    assert (
        '"type": "done"'
        in send("org/chat-model", "关闭后", conversation_id=key, include_history=False).text
    )
    assert sent[4]["messages"] == [{"role": "user", "content": "关闭后"}]

    conversation = client.get(f"/api/chats/{key}").json()
    assert conversation["conversation"]["online_target"]["model"] == "org/chat-model"
    assert [m["model"] for m in conversation["messages"] if m["role"] == "assistant"] == [
        "shared-name",
        "org/chat-model",
        "org/chat-model",
        "shared-name",
        "org/chat-model",
    ]


def test_online_history_caps_turns_and_bytes_and_excludes_attachment_turns(client, app):
    repo = app.state.chat_repo
    key = repo.create_conversation(
        online_target={"provider_id": "synthetic", "revision": 1, "model": "demo"}
    )
    for i in range(10):
        msg = repo.start_turn(key, f"第{i}问", "demo")
        repo.finish(msg, f"第{i}答", "complete")
    attached = repo.start_turn(key, "带图的问题", "demo", ["synthetic-image"])
    repo.finish(attached, "带图的回复", "complete")
    turns = repo.online_history(key)
    assert len(turns) == 16
    assert turns[0] == {"role": "user", "content": "第2问"}
    assert turns[-1] == {"role": "assistant", "content": "第9答"}
    large = repo.start_turn(key, "合" * 4000, "demo")
    repo.finish(large, "超过预算", "complete")
    assert not repo.online_history(key)


class FakeDeviceStore:
    name = "windows"

    def __init__(self):
        self.items = {}

    def read(self, account):
        return self.items.get(account)

    def write(self, account, secret):
        self.items[account] = secret

    def remove(self, account):
        self.items.pop(account, None)


def test_device_key_survives_restart_and_is_revoked_by_address_change(app, tmp_path, monkeypatch):
    store = FakeDeviceStore()
    monkeypatch.setattr("app.main.platform_credential_store", lambda: store)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.get(URL).json()["device_key_store"] == "windows"
        row = add(client)
        key = row["provider_id"]
        resource = f"{URL}/{key}"
        credential = resource + "/credential?expected_revision=1"
        response = client.put(credential, json={"remember_key": True})
        assert SECRET not in response.text
        assert response.json()["credential_storage"] == "device"
        assert response.json()["revision"] == 1
        assert len(store.items) == 1
        for path in tmp_path.glob("test.db*"):
            assert SECRET.encode() not in path.read_bytes()

    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        row = client.get(URL).json()["external_providers"][0]
        assert row["status"] == "configured" and row["credential_storage"] == "device"
        assert (
            app.state.chat_providers.resolve(key, 1, "shared-name")[1].get_secret_value() == SECRET
        )
        assert client.put(credential, json={"api_key": "rotated-synthetic-key"}).status_code == 200
        assert list(store.items.values()) == ["rotated-synthetic-key"]
        changed = {**CUSTOM, "base_url": "https://other.example.com/v1"}
        result = client.put(resource + "?expected_revision=1", json={"profile": changed})
        assert result.json()["status"] == "missing_key"
        assert not store.items

    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        result = client.put(
            resource + "/credential?expected_revision=2",
            json={"api_key": "second-destination-synthetic", "remember_key": True},
        )
        assert result.json()["credential_storage"] == "device"
        assert (
            client.put(resource + "/credential?expected_revision=2", json={"api_key": None}).json()[
                "status"
            ]
            == "missing_key"
        )
        assert not store.items


def test_explicit_device_save_has_no_plaintext_fallback(app, monkeypatch):
    from app.store.device_credentials import DeviceCredentialError

    class LockedStore(FakeDeviceStore):
        def write(self, account, secret):
            raise DeviceCredentialError

        def read(self, account):
            raise DeviceCredentialError

    monkeypatch.setattr("app.main.platform_credential_store", LockedStore)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        failed = client.post(URL, json={"profile": CUSTOM, "api_key": SECRET, "remember_key": True})
        assert failed.status_code == 422 and SECRET not in failed.text
        assert client.get(URL).json()["external_providers"] == []
        row = add(client)
        assert row["credential_storage"] == "memory"
        assert not row["remember_key"]
