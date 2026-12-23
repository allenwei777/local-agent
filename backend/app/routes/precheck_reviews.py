"""HTTP surface for Aim 3 material review tasks, drafts and confirmations."""

from __future__ import annotations

from typing import Callable

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.precheck_review_service import PrecheckReviewError, PrecheckReviewService


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    material_id: str = Field(min_length=1, max_length=128)
    rule_set_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    event: str = Field(min_length=1, max_length=32)
    applicant: str = Field(min_length=1, max_length=32)


class ConfirmInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    draft_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class CleanupInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    older_than_days: int | None = Field(default=None, ge=0, le=3650)
    dry_run: bool = False


def make_router(get_service: Callable[[], PrecheckReviewService]) -> APIRouter:
    router = APIRouter(prefix="/api/precheck/reviews")

    def fail(exc: PrecheckReviewError) -> JSONResponse:
        body = {"code": exc.code, "message": exc.message}
        if exc.detail is not None:
            body["detail"] = exc.detail
        return JSONResponse(body, status_code=exc.status, headers={"Cache-Control": "no-store"})

    @router.post("", status_code=201)
    async def create(data: ReviewInput):
        try:
            return await get_service().review(
                data.material_id, data.rule_set_id, data.version, data.event, data.applicant
            )
        except PrecheckReviewError as exc:
            return fail(exc)

    @router.get("")
    def list_reviews(limit: int = 50, status: str | None = None, include_archived: bool = False,
                     archived_only: bool = False, q: str | None = None):
        return get_service().list(
            limit, status=status, include_archived=include_archived,
            archived_only=archived_only, q=q,
        )

    @router.get("/config")
    def read_config():
        return get_service().config()

    @router.post("/cleanup")
    def cleanup(data: CleanupInput):
        return get_service().cleanup(data.older_than_days, dry_run=data.dry_run)

    @router.post("/{review_id}/confirm")
    def confirm(review_id: str, data: ConfirmInput):
        try:
            return get_service().confirm(review_id, data.draft_id)
        except PrecheckReviewError as exc:
            return fail(exc)

    @router.post("/{review_id}/cancel")
    def cancel(review_id: str):
        try:
            return get_service().cancel(review_id)
        except PrecheckReviewError as exc:
            return fail(exc)

    @router.post("/{review_id}/retry")
    async def retry(review_id: str):
        try:
            return await get_service().retry(review_id)
        except PrecheckReviewError as exc:
            return fail(exc)

    @router.post("/{review_id}/archive")
    def archive(review_id: str):
        try:
            return get_service().archive(review_id, archived=True)
        except PrecheckReviewError as exc:
            return fail(exc)

    @router.post("/{review_id}/unarchive")
    def unarchive(review_id: str):
        try:
            return get_service().archive(review_id, archived=False)
        except PrecheckReviewError as exc:
            return fail(exc)

    @router.delete("/{review_id}")
    def delete_review(review_id: str):
        try:
            return get_service().delete(review_id)
        except PrecheckReviewError as exc:
            return fail(exc)

    @router.get("/{review_id}")
    def get_review(review_id: str):
        try:
            return get_service().get(review_id)
        except PrecheckReviewError as exc:
            return fail(exc)

    return router
