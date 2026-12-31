"""Explicit, bounded checks against the configured OpenAI-compatible endpoint."""

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable

import httpx
from pydantic import SecretStr


class ProbeError(Exception):
    """Only fixed messages may cross the API boundary."""


def model_ids(raw: bytes, secret: SecretStr) -> list[str]:
    rows = json.loads(raw)["data"]
    if not isinstance(rows, list):
        raise ValueError
    ids = {}
    for row in rows:
        name = row.get("id") if isinstance(row, dict) else None
        if (
            isinstance(name, str)
            and 0 < len(name) <= 200
            and name.isprintable()
            and name.strip() == name
            and secret.get_secret_value() not in name
        ):
            ids[name] = None
    if rows and not ids:
        raise ValueError
    return list(ids)


async def bounded_chunks(response: httpx.Response) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > 2_000_000:
            raise ProbeError("服务响应过大")
        yield chunk


async def events(response: httpx.Response) -> AsyncIterator[str]:
    """Split bytes before decoding so UTF-8 and CRLF may span chunks."""
    pending = bytearray()
    boundary = re.compile(rb"\r?\n\r?\n")
    async for chunk in bounded_chunks(response):
        start = max(0, len(pending) - 3)
        pending.extend(chunk)
        while match := boundary.search(pending, start):
            frame = pending[: match.start()].decode()
            del pending[: match.end()]
            start = 0
            data = [line[5:].lstrip() for line in frame.split("\n") if line.startswith("data:")]
            if data:
                yield "\n".join(data).strip()
    if pending.strip() == b"data: [DONE]":
        yield "[DONE]"


Progress = Callable[[str], None]


async def check_stream(response: httpx.Response, report: Progress):
    preview = ""
    content = finished = False
    async for text in events(response):
        if text == "[DONE]":
            if content and finished:
                if preview.strip() == "OK":
                    report("ok_reply")
                return
            break
        event = json.loads(text)
        if not isinstance(event, dict) or "error" in event:
            raise ValueError
        choices = event.get("choices")
        if choices == [] and "usage" in event:
            continue
        if not isinstance(choices, list) or len(choices) != 1 or finished:
            raise ValueError
        choice = choices[0]
        delta = choice.get("delta") or {}
        if delta.get("tool_calls") or delta.get("function_call"):
            raise ValueError
        piece = delta.get("content")
        if isinstance(piece, str):
            preview = (preview + piece)[:16] + ("…" if len(preview) + len(piece) > 16 else "")
            if not content and piece.strip():
                content = True
                report("content")
        reason = choice.get("finish_reason")
        if reason == "length":
            raise ProbeError("服务已响应，但输出达到 64 tokens 上限，未验证完整回复。")
        if reason not in (None, "stop"):
            raise ProbeError("模型未正常结束回复")
        finished = reason == "stop"
    raise ProbeError("未收到完整的流式正文，请检查模型和网关的流式对话支持。")


async def probe(
    base_url: str,
    secret: SecretStr,
    model: str | None,
    transport=None,
    *,
    progress: Progress | None = None,
) -> dict:
    total = 90 if model else 30
    read = 60 if model else 15
    received_content = False

    def report(stage: str):
        nonlocal received_content
        if stage == "content":
            received_content = True
        if progress:
            progress(stage)

    path = "/chat/completions" if model else "/models"
    payload = (
        {
            "model": model,
            "stream": True,
            "max_tokens": 64,
            "messages": [{"role": "user", "content": "Reply OK"}],
        }
        if model
        else None
    )
    try:
        async with (
            asyncio.timeout(total),
            provider_client(secret, read, transport) as client,
        ):
            async with client.stream(
                "POST" if model else "GET", base_url + path, json=payload
            ) as response:
                require_success(response, model is not None)
                report("headers")
                if not model:
                    raw = bytearray()
                    async for chunk in bounded_chunks(response):
                        raw.extend(chunk)
                    return {"models": model_ids(raw, secret)}
                await check_stream(response, report)
                return {"ok": True}
    except httpx.ConnectTimeout:
        raise ProbeError("建立连接超时（10 秒），请检查网络和服务地址。") from None
    except httpx.ReadTimeout:
        if not model:
            message = "读取模型列表超时（15 秒），可稍后重试或手动输入模型 ID。"
        elif received_content:
            message = "已收到部分正文，流式输出中断超过 60 秒。"
        else:
            message = "等待模型响应超时（60 秒未收到新数据），服务可能繁忙。"
        raise ProbeError(message) from None
    except httpx.TimeoutException:
        raise ProbeError("发送请求超时（10 秒），请检查网络后重试。") from None
    except TimeoutError:
        raise ProbeError(f"本次请求总耗时达到 {total} 秒上限，已停止等待。") from None
    except httpx.HTTPError:
        raise ProbeError("连接失败，请检查网络、地址和 HTTPS 证书") from None
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ProbeError("响应格式不符合 OpenAI 兼容协议") from None


def provider_client(secret: SecretStr, read: int, transport=None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(10, read=read),
        transport=transport,
        headers={
            "Authorization": "Bearer " + secret.get_secret_value(),
            "Accept-Encoding": "identity",
        },
    )


def require_success(response: httpx.Response, chat: bool):
    if response.status_code != 200:
        raise ProbeError(
            {
                401: "密钥无效或已过期",
                403: "无权访问该服务或模型",
                429: "服务限流或额度不足，请稍后重试",
                404: "请检查基础地址和模型 ID" if chat else "未找到模型目录，可手动输入模型 ID",
            }.get(
                response.status_code,
                f"服务返回 HTTP {response.status_code}，请检查地址和配置",
            )
        )
