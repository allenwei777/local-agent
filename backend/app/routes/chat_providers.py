"""Local configuration and explicit checks. Never echo validation inputs containing credentials."""

import asyncio
import json
from contextlib import aclosing
from time import monotonic

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from app.chat_providers import CredentialWrite, ModelId, ProviderWrite
from app.online_chat import online_tokens
from app.provider_probe import ProbeError
from app.store.chat_providers import RevisionConflict
from app.store.device_credentials import DeviceCredentialError

PREFIX = "/api/chat/providers"


class ProviderRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def protected(request: Request):
            try:
                return await handle(request)
            except RequestValidationError as exc:
                # FastAPI's default 422 detail may contain the entire input object.
                raise HTTPException(
                    422, "请检查服务名称、基础地址、模型列表、密钥和版本号"
                ) from exc
            except KeyError as exc:
                raise HTTPException(404, "服务配置不存在") from exc
            except RevisionConflict as exc:
                raise HTTPException(409, "服务配置已变更，请刷新后重试") from exc
            except ProbeError as exc:
                raise HTTPException(422, str(exc)) from exc
            except DeviceCredentialError:
                raise HTTPException(422, "系统凭据库操作失败，请检查是否已解锁或允许访问。") from None

        return protected


router = APIRouter(prefix=PREFIX, tags=["chat providers"], route_class=ProviderRoute)


@router.get("")
async def catalog(request: Request):
    return request.app.state.chat_providers.catalog()


@router.post("", status_code=201)
async def create(request: Request, body: ProviderWrite):
    return request.app.state.chat_providers.create(body)


@router.put("/{key}")
async def replace(
    request: Request, key: str, body: ProviderWrite, expected_revision: int = Query(ge=1)
):
    return request.app.state.chat_providers.replace(key, expected_revision, body)


@router.put("/{key}/credential")
async def set_credential(
    request: Request, key: str, body: CredentialWrite, expected_revision: int = Query(ge=1)
):
    try:
        return request.app.state.chat_providers.set_credential(key, expected_revision, body)
    except ProbeError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/{key}", status_code=204)
async def delete(request: Request, key: str, expected_revision: int = Query(ge=1)):
    request.app.state.chat_providers.delete(key, expected_revision)


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: int = Field(ge=1)
    model: ModelId | None = None


@router.post("/{key}/check")
async def check(request: Request, key: str, body: CheckRequest):
    if request.headers.get("accept") == "application/x-ndjson":
        return StreamingResponse(
            check_events(request.app.state.chat_providers, key, body),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )
    try:
        return await request.app.state.chat_providers.check(key, body.expected_revision, body.model)
    except ProbeError as exc:
        raise HTTPException(422, str(exc)) from exc


async def check_events(service, key: str, body: CheckRequest):
    """Only emit fixed progress markers, safe errors and the validated result."""
    started = monotonic()
    events = asyncio.Queue()

    def emit(stage, **data):
        events.put_nowait({"stage": stage, "ms": round((monotonic() - started) * 1000), **data})

    async def run():
        try:
            result = await service.check(key, body.expected_revision, body.model, progress=emit)
            emit("done", **result)
        except ProbeError as exc:
            emit("error", detail=str(exc))
        except (KeyError, RevisionConflict):
            emit("error", detail="服务配置已变更，请刷新后重试。")
        except Exception:
            emit("error", detail="本机验证失败，请检查服务状态。")

    # StreamingResponse cancels the iterator when the browser disconnects.
    task = asyncio.create_task(run())
    try:
        while True:
            event = await events.get()
            yield json.dumps(event) + "\n"
            if event["stage"] in {"done", "error"}:
                return
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class OnlineChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    expected_revision: int = Field(ge=1)
    model: ModelId
    message: str = Field(min_length=1, max_length=32_000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)
    confirmed: bool
    include_history: bool = False


@router.post("/{key}/stream")
async def online_chat(request: Request, key: str, body: OnlineChatRequest):
    if not body.confirmed:
        raise HTTPException(422, "请先确认将本轮文字发送到在线服务。")
    state = request.app.state
    repo = state.chat_repo
    target = {"provider_id": key, "revision": body.expected_revision, "model": body.model}
    if state.chat_lock.locked():
        raise HTTPException(409, "已有生成正在进行，请先等待或停止。")
    await state.chat_lock.acquire()
    try:
        state.chat_providers.resolve(key, body.expected_revision, body.model)
        conversation_id = body.conversation_id
        history = None
        if conversation_id:
            existing = repo.get(conversation_id)
            if not existing:
                raise HTTPException(404, "会话不存在。")
            bound = existing["online_target"]
            if (
                not bound
                or bound.get("provider_id") != key
                or bound.get("revision") != body.expected_revision
            ):
                raise HTTPException(409, "此会话属于其他服务或配置版本，请新开对话。")
            if body.include_history:
                history = repo.online_history(conversation_id)
        else:
            conversation_id = repo.create_conversation(body.message[:60], online_target=target)
        message_id = repo.start_turn(
            conversation_id, body.message, body.model, online_target=target
        )
        state.active_conversation = conversation_id
    except ProbeError as exc:
        state.chat_lock.release()
        raise HTTPException(422, str(exc)) from exc
    except BaseException:
        state.chat_lock.release()
        raise

    def event(kind: str, **fields):
        data = {"type": kind, "conversation_id": conversation_id, **fields}
        return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def generate():
        pieces = []
        status = "interrupted"
        error = None
        try:
            yield event("meta", message_id=message_id, model=body.model, mode="chat")
            base_url, secret = state.chat_providers.resolve(key, body.expected_revision, body.model)
            async with aclosing(
                online_tokens(base_url, secret, body.model, body.message, history=history)
            ) as stream:
                async for piece in stream:
                    pieces.append(piece)
                    yield event("token", content=piece)
            status = "complete"
        except (KeyError, RevisionConflict):
            status, error = "error", "服务配置已变更，请新开对话。"
        except ProbeError as exc:
            status, error = "error", str(exc)
        except Exception:
            status, error = "error", "在线生成失败，请检查服务状态。"
        finally:
            try:
                repo.finish(message_id, "".join(pieces), status, error)
            finally:
                state.active_conversation = None
                state.chat_lock.release()
        if error:
            yield event("error", error=error)
        else:
            yield event("done", message_id=message_id)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
