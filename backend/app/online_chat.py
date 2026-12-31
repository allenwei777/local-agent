"""Stream an online text turn with optional, bounded conversation history."""

import asyncio
import json
from collections.abc import AsyncIterator

import httpx
from pydantic import SecretStr

from app.provider_probe import ProbeError, events, provider_client, require_success

MAX_OUTPUT_TOKENS = 4096


async def online_tokens(
    base_url: str,
    key: SecretStr,
    model: str,
    message: str,
    *,
    history: list[dict[str, str]] | None = None,
) -> AsyncIterator[str]:
    payload = {
        "model": model,
        "messages": [*(history or []), {"role": "user", "content": message}],
        "stream": True,
        "max_tokens": MAX_OUTPUT_TOKENS,
    }
    secret = key.get_secret_value()
    pending = ""
    produced = False
    finish = None
    try:
        async with (
            asyncio.timeout(300),
            provider_client(key, read=120) as client,
            client.stream("POST", base_url + "/chat/completions", json=payload) as response,
        ):
            require_success(response, chat=True)
            async for frame in events(response):
                if frame == "[DONE]":
                    if finish == "length":
                        raise ProbeError("已达到输出上限，部分回复已保存。")
                    if (produced or pending.strip()) and finish == "stop":
                        if pending:
                            yield pending
                        return
                    break
                event = json.loads(frame)
                if "error" in event:
                    raise ProbeError("在线服务在生成过程中返回错误。")
                choices = event["choices"]
                if choices == [] and "usage" in event:
                    continue
                if not isinstance(choices, list) or len(choices) != 1 or finish is not None:
                    raise ValueError
                choice = choices[0]
                delta = choice.get("delta") or {}
                if delta.get("tool_calls") or delta.get("function_call"):
                    raise ProbeError("当前在线对话仅支持纯文本回复。")
                piece = delta.get("content")
                if isinstance(piece, str) and piece:
                    # Hold a partial credential at chunk boundaries. Never emit a
                    # reflected Bearer key in the response or store it in history.
                    combined = pending + piece
                    pending = ""
                    while combined:
                        match = combined.find(secret)
                        if match >= 0:
                            yield combined[:match] + "[已隐藏凭据]"
                            produced = True
                            combined = combined[match + len(secret) :]
                            continue
                        start = max(0, len(combined) - len(secret) + 1)
                        suffix = next(
                            (
                                i
                                for i in range(start, len(combined))
                                if secret.startswith(combined[i:])
                            ),
                            len(combined),
                        )
                        safe, pending = combined[:suffix], combined[suffix:]
                        if safe:
                            produced |= bool(safe.strip())
                            yield safe
                        break
                finish = choice.get("finish_reason")
                if finish not in (None, "stop", "length"):
                    raise ProbeError("在线模型未正常结束回复。")
            raise ProbeError("在线服务未返回完整的流式回复。")
    except httpx.ConnectTimeout:
        raise ProbeError("连接在线服务超时，请检查网络和服务地址。") from None
    except httpx.ReadTimeout:
        raise ProbeError("等待在线服务返回数据超时。") from None
    except TimeoutError:
        raise ProbeError("在线回复已达到 5 分钟总时限。") from None
    except httpx.HTTPError:
        raise ProbeError("在线服务连接中断，请检查网络。") from None
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        raise ProbeError("在线服务的回复格式不符合 OpenAI 兼容协议。") from None
