"""HTTP surface for Aim 3 frozen precheck rule-set versions."""

from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.precheck_contract import ContractError, load_json
from app.precheck_rule_service import PrecheckRuleSetError, PrecheckRuleSetService


def make_router(get_service: Callable[[], PrecheckRuleSetService]) -> APIRouter:
    router = APIRouter(prefix="/api/precheck/rule-sets")

    def fail(exc: PrecheckRuleSetError) -> JSONResponse:
        body = {"code": exc.code, "message": exc.message}
        if exc.detail is not None:
            body["detail"] = exc.detail
        return JSONResponse(body, status_code=exc.status, headers={"Cache-Control": "no-store"})

    @router.post("", status_code=201)
    async def import_rule_set(request: Request):
        raw = await request.body()
        try:
            rule_set = load_json(raw)
        except ContractError as exc:
            status = 413 if exc.code == "input_too_large" else 422
            return JSONResponse(
                {"code": "invalid_json", "message": "规则集 JSON 输入无效",
                 "detail": exc.as_dict()},
                status_code=status,
                headers={"Cache-Control": "no-store"},
            )
        try:
            return get_service().import_rule_set(rule_set)
        except PrecheckRuleSetError as exc:
            return fail(exc)

    @router.get("")
    def list_versions(rule_set_id: str | None = None):
        return get_service().list_versions(rule_set_id)

    @router.get("/{rule_set_id}/versions/{version}")
    def get_version(rule_set_id: str, version: str):
        try:
            return get_service().get_version(rule_set_id, version)
        except PrecheckRuleSetError as exc:
            return fail(exc)

    @router.post("/{rule_set_id}/versions/{version}/activate")
    def activate(rule_set_id: str, version: str):
        try:
            return get_service().activate(rule_set_id, version)
        except PrecheckRuleSetError as exc:
            return fail(exc)

    @router.put("/{rule_set_id}/versions/{version}")
    @router.patch("/{rule_set_id}/versions/{version}")
    async def reject_modification(rule_set_id: str, version: str):
        try:
            get_service().reject_modification(rule_set_id, version)
        except PrecheckRuleSetError as exc:
            return fail(exc)

    return router
