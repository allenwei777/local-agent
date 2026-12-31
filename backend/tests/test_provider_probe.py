"""Simulated requests only. No real credentials or network access."""

import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.provider_probe import ProbeError, probe

BASE = "https://gateway.example.com/tenant/v1"
TOKEN = SecretStr("simulated-bearer-key")
MODEL = "sample/model"
CHUNK = 'data: {"choices":[{"delta":{"content":"你好"}}]}\r\n\r\n'
STOP = 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
DONE = "data: [DONE]\n\n"


async def test_directory_auth_prefix_and_no_echo():
    def reply(request):
        assert request.method == "GET" and not request.content
        assert str(request.url) == BASE + "/models"
        assert request.headers["Authorization"] == "Bearer " + TOKEN.get_secret_value()
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": MODEL},
                    {"id": MODEL},
                    {"id": "other"},
                    None,
                    {"id": " "},
                    {"id": TOKEN.get_secret_value()},
                    {"id": "bad\nvalue"},
                ]
            },
        )

    assert await probe(BASE, TOKEN, None, httpx.MockTransport(reply)) == {
        "models": [MODEL, "other"]
    }


class Fragmented(httpx.AsyncByteStream):
    closed = False

    async def __aiter__(self):
        usage = 'data: {"choices":[],"usage":{"total_tokens":3}}\n\n'
        for byte in (": heartbeat\n\n" + CHUNK + STOP + usage + DONE).encode():
            yield bytes([byte])
        pytest.fail("Should stop reading after [DONE]")

    async def aclose(self):
        self.closed = True


async def test_only_fixed_test_text_and_close_on_done():
    stream = Fragmented()

    def reply(request):
        assert request.method == "POST"
        assert str(request.url) == BASE + "/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + TOKEN.get_secret_value()
        assert json.loads(request.content) == {
            "stream": True,
            "model": MODEL,
            "max_tokens": 64,
            "messages": [{"role": "user", "content": "Reply OK"}],
        }
        return httpx.Response(200, stream=stream)

    assert await probe(BASE, TOKEN, MODEL, httpx.MockTransport(reply)) == {"ok": True}
    assert stream.closed


@pytest.mark.parametrize(
    "raw",
    [
        CHUNK + STOP,
        CHUNK + DONE,
        STOP + DONE,
        CHUNK + STOP.replace("stop", "length") + DONE,
        'data: {"error":{"message":"private"}}\n\n' + DONE,
        CHUNK + 'data: {"choices":[{"delta":{"tool_calls":[{}]}}]}\n\n' + STOP + DONE,
        "data: invalid\n\n",
        "x" * 2_000_001,
    ],
)
async def test_partial_or_invalid_stream(raw):
    with pytest.raises(ProbeError) as exc:
        await probe(
            BASE, TOKEN, MODEL, httpx.MockTransport(lambda r: httpx.Response(200, text=raw))
        )
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("status", [301, 307, 401, 403, 404, 429, 500, 503, 200])
async def test_no_retry_no_redirect_no_response_echo(status):
    calls = []

    def reply(request):
        calls.append(str(request.url))
        return httpx.Response(
            status, headers={"Location": "https://example.com/"}, text="sensitive"
        )

    with pytest.raises(ProbeError) as exc:
        await probe(BASE, TOKEN, None, httpx.MockTransport(reply))
    assert calls == [BASE + "/models"]
    assert "sensitive" not in str(exc.value)


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError, asyncio.CancelledError])
async def test_transport_failures_and_cancellation(error):
    def fail(request):
        raise error("sensitive")

    expected = asyncio.CancelledError if error == asyncio.CancelledError else ProbeError
    with pytest.raises(expected) as exc:
        await probe(BASE, TOKEN, MODEL, httpx.MockTransport(fail))
    if expected == ProbeError:
        assert "sensitive" not in str(exc.value)


@pytest.mark.parametrize(
    "model,error,match",
    [
        (None, httpx.ReadTimeout, "模型列表"),
        (MODEL, httpx.ReadTimeout, "等待模型响应"),
        (MODEL, httpx.ConnectTimeout, "建立连接"),
        (MODEL, httpx.WriteTimeout, "发送请求"),
        (MODEL, TimeoutError, "90 秒"),
        (None, TimeoutError, "30 秒"),
    ],
)
async def test_timeout_stages(model, error, match):
    def fail(request):
        limits = request.extensions["timeout"]
        assert limits["connect"] == 10
        assert limits["read"] == (60 if model else 15)
        raise error("sensitive")

    with pytest.raises(ProbeError, match=match):
        await probe(BASE, TOKEN, model, httpx.MockTransport(fail))


async def test_stream_timeout_after_content():
    class Slow(Fragmented):
        async def __aiter__(self):
            yield CHUNK.encode()
            raise httpx.ReadTimeout("sensitive")

    stages = []
    stream = Slow()
    transport = httpx.MockTransport(lambda r: httpx.Response(200, stream=stream))
    with pytest.raises(ProbeError, match="部分正文"):
        await probe(BASE, TOKEN, MODEL, transport, progress=stages.append)
    assert stages == ["headers", "content"]
    assert stream.closed


async def test_only_fixed_reply_marker():
    for text, marker in [("OK", ["ok_reply"]), ("private", [])]:
        stages = []
        raw = CHUNK.replace("你好", text) + STOP + DONE
        transport = httpx.MockTransport(lambda r: httpx.Response(200, text=raw))
        await probe(BASE, TOKEN, MODEL, transport, progress=stages.append)
        assert stages == ["headers", "content", *marker]
