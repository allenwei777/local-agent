"""HTTP surface for conversational precheck rule authoring."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.precheck_domains import DEFAULT_DOMAIN, list_domains
from app.precheck_rule_authoring_service import PrecheckRuleAuthoringService, RuleAuthoringError


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class MessageInput(Strict):
    message: str = Field(min_length=1, max_length=8000)
    domain: str = Field(default=DEFAULT_DOMAIN, min_length=1, max_length=64)


class SourceInput(Strict):
    source: str = Field(min_length=1, max_length=8000)


class RevisionInput(Strict):
    base_revision: int = Field(ge=1, le=999)
    draft: dict[str, Any]
    note: str | None = Field(default=None, max_length=500)


class PublishInput(Strict):
    revision: int = Field(ge=1, le=999)
    draft_sha: str = Field(pattern=r"^[0-9a-f]{64}$")


def make_router(get_service: Callable[[], PrecheckRuleAuthoringService]) -> APIRouter:
    router = APIRouter(prefix="/api/precheck/rule-authoring")

    def fail(exc: RuleAuthoringError) -> JSONResponse:
        body = {"code": exc.code, "message": exc.message}
        if exc.detail is not None:
            body["detail"] = exc.detail
        return JSONResponse(body, status_code=exc.status, headers={"Cache-Control": "no-store"})

    @router.get("/domains")
    def domains():
        return {"domains": list_domains()}

    @router.post("/sessions", status_code=201)
    async def create(data: MessageInput):
        try:
            return await get_service().create(data.message, data.domain)
        except RuleAuthoringError as exc:
            return fail(exc)

    @router.get("/sessions")
    def list_sessions():
        return {"sessions": get_service().repo.sessions()}

    @router.get("/sessions/{key}")
    def read(key: str):
        try:
            return get_service().view(key)
        except RuleAuthoringError as exc:
            return fail(exc)

    @router.post("/sessions/{key}/messages")
    async def send_message(key: str, data: MessageInput):
        try:
            return await get_service().send_message(key, data.message)
        except RuleAuthoringError as exc:
            return fail(exc)

    @router.put("/sessions/{key}/source")
    def update_source(key: str, data: SourceInput):
        try:
            return get_service().update_source(key, data.source)
        except RuleAuthoringError as exc:
            return fail(exc)

    @router.post("/sessions/{key}/draft")
    async def generate(key: str):
        try:
            return await get_service().generate(key)
        except RuleAuthoringError as exc:
            return fail(exc)

    @router.post("/sessions/{key}/revisions", status_code=201)
    def revise(key: str, data: RevisionInput):
        try:
            return get_service().revise(key, data.base_revision, data.draft, data.note)
        except RuleAuthoringError as exc:
            return fail(exc)

    @router.post("/sessions/{key}/publish")
    def publish(key: str, data: PublishInput):
        try:
            return get_service().publish(key, data.revision, data.draft_sha)
        except RuleAuthoringError as exc:
            return fail(exc)

    return router
