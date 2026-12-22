"""Local-only Ollama adapter. Never uses proxies or downloads models implicitly."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence

import httpx

from app.config import Settings
from app.schemas import ChatMessage


class ModelError(Exception):
    """Safe user-facing error, without upstream paths or response bodies."""


class OllamaChatModel:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        self._transport = transport

    def _client(self, *, discovery: bool = False) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._settings.ollama_base_url,
            transport=self._transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(
                5 if discovery else self._settings.model_timeout_seconds, connect=3, pool=3
            ),
        )

    async def list_models(self) -> list[dict]:
        try:
            async with self._client(discovery=True) as client:
                response = await client.get("/api/tags")
                response.raise_for_status()
                if response.is_redirect:
                    raise ModelError("Ollama redirects are not allowed.")
                data = response.json()
                return [
                    {
                        "name": m["name"],
                        "size": m.get("size", 0),
                        "capabilities": m.get("capabilities", ["completion"]),
                    }
                    for m in data["models"]
                    if isinstance(m.get("name"), str)
                    and not m.get("remote_host")
                    and "cloud" not in m["name"].lower()
                ]
        except httpx.HTTPError as exc:
            raise ModelError("Ollama unavailable. Start the local service and retry.") from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise ModelError("Invalid model list from Ollama.") from exc

    async def validate_model(self, name: str) -> list[str]:
        models = await self.list_models()
        if name not in {m["name"] for m in models}:
            raise ModelError("Model is not installed locally. Select an installed model.")
        # Reject downloaded cloud stubs and embedding-only models.
        try:
            async with self._client(discovery=True) as client:
                response = await client.post("/api/show", json={"model": name})
                response.raise_for_status()
                data = response.json()
                capabilities = data.get("capabilities", [])
                if (
                    data.get("remote_model")
                    or data.get("remote_host")
                    or "cloud" in name.lower()
                    or "completion" not in capabilities
                ):
                    raise ModelError(
                        "Select a local chat model; cloud and embedding models are blocked."
                    )
                return list(capabilities)
        except httpx.HTTPError as exc:
            raise ModelError("Could not verify the local model capabilities.") from exc
        except (ValueError, TypeError) as exc:
            raise ModelError("Invalid model metadata from Ollama.") from exc

    async def tool_chat(self, messages: list[dict], *, model: str, tools: list[dict]) -> dict:
        try:
            async with self._client() as client:
                response = await client.post(
                    "/api/chat",
                    json={
                        "model": model,
                        "messages": messages,
                        "tools": tools,
                        "think": False,
                        "stream": False,
                        "options": {
                            "num_ctx": self._settings.num_ctx,
                            "num_predict": self._settings.num_predict,
                        },
                    },
                )
                response.raise_for_status()
                return response.json()["message"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ModelError("Local tool-calling request failed") from exc

    @staticmethod
    def _options(num_ctx, num_predict, temperature, extra_options):
        options = {
            "num_ctx": num_ctx,
            "num_predict": num_predict,
            **({"temperature": temperature} if temperature is not None else {}),
        }
        for key in ("top_p", "top_k", "repeat_penalty", "seed"):
            value = (extra_options or {}).get(key)
            if value is not None:
                options[key] = value
        return options

    @staticmethod
    def _think_value(reasoning: bool, effort: str | None):
        if effort in ("low", "high", "xhigh"):
            return effort
        if effort == "off":
            return False
        return reasoning

    async def astream_events(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        num_ctx: int | None = None,
        temperature: float | None = None,
        reasoning: bool = False,
        num_predict: int | None = None,
        effort: str | None = None,
        extra_options: dict | None = None,
    ) -> AsyncIterator[tuple[str, str]]:
        """Yield ("thinking"|"token"|"usage", text) chunks as they arrive."""
        payload = {
            "model": model,
            "messages": [m.model_dump(exclude_none=True) for m in messages],
            "stream": True,
            "think": self._think_value(reasoning, effort),
            "options": self._options(
                num_ctx or self._settings.num_ctx,
                num_predict or self._settings.num_predict,
                temperature,
                extra_options,
            ),
        }
        try:
            async with self._client() as client:
                async with client.stream("POST", "/api/chat", json=payload) as response:
                    response.raise_for_status()
                    completed = False
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        if data.get("error"):
                            raise ModelError("Local model failed during generation.")
                        message = data.get("message") or {}
                        thinking = message.get("thinking") or ""
                        if thinking:
                            yield "thinking", thinking
                        text = message.get("content") or ""
                        if text:
                            yield "token", text
                        if data.get("done"):
                            prompt_tokens = data.get("prompt_eval_count")
                            completion_tokens = data.get("eval_count")
                            if prompt_tokens is not None or completion_tokens is not None:
                                yield "usage", json.dumps({
                                    "prompt_tokens": prompt_tokens or 0,
                                    "completion_tokens": completion_tokens or 0,
                                })
                            if data.get("done_reason") == "length":
                                raise ModelError("回答达到生成预算上限，请缩小问题范围或增加生成预算。")
                            completed = True
                            break
                    if not completed:
                        raise ModelError("Model stream ended before completion. Please retry.")
        except httpx.TimeoutException as exc:
            raise ModelError(
                "Local model timed out. Try a shorter prompt or smaller model."
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelError(
                "Local model request failed. Check Ollama and the installed model."
            ) from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise ModelError("Invalid response from the local model.") from exc

    async def achat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        stream: bool = True,
        num_ctx: int | None = None,
        temperature: float | None = None,
        reasoning: bool = False,
        num_predict: int | None = None,
        effort: str | None = None,
        extra_options: dict | None = None,
    ) -> AsyncIterator[str]:
        """Yield answer content only; thinking is exposed through astream_events."""
        if stream:
            async for kind, text in self.astream_events(
                messages,
                model=model,
                num_ctx=num_ctx,
                temperature=temperature,
                reasoning=reasoning,
                num_predict=num_predict,
                effort=effort,
                extra_options=extra_options,
            ):
                if kind == "token":
                    yield text
            return
        payload = {
            "model": model,
            "messages": [m.model_dump(exclude_none=True) for m in messages],
            "stream": False,
            "think": self._think_value(reasoning, effort),
            "options": self._options(
                num_ctx or self._settings.num_ctx,
                num_predict or self._settings.num_predict,
                temperature,
                extra_options,
            ),
        }
        try:
            async with self._client() as client:
                response = await client.post("/api/chat", json=payload)
                response.raise_for_status()
                data = response.json()
                if data.get("error"):
                    raise ModelError("Local model rejected the request.")
                yield data["message"]["content"]
        except httpx.TimeoutException as exc:
            raise ModelError(
                "Local model timed out. Try a shorter prompt or smaller model."
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelError(
                "Local model request failed. Check Ollama and the installed model."
            ) from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise ModelError("Invalid response from the local model.") from exc


class OllamaEmbeddingModel:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def aembed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        async with httpx.AsyncClient(
            base_url=self._settings.ollama_base_url, trust_env=False, timeout=120
        ) as client:
            response = await client.post(
                "/api/embed",
                json={
                    "model": self._settings.embedding_model,
                    "input": list(texts),
                    "truncate": False,
                },
            )
            response.raise_for_status()
            return response.json()["embeddings"]
