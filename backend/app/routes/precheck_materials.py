"""HTTP surface for Aim 3 uploaded precheck materials."""

from __future__ import annotations

from typing import Annotated, Callable

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import JSONResponse

from app.precheck_material_service import PrecheckMaterialError, PrecheckMaterialService


def make_router(get_service: Callable[[], PrecheckMaterialService]) -> APIRouter:
    router = APIRouter(prefix="/api/precheck/materials")

    def fail(exc: PrecheckMaterialError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message},
                            status_code=exc.status, headers={"Cache-Control": "no-store"})

    @router.post("", status_code=201)
    async def upload(files: Annotated[list[UploadFile], File()]):
        if not files:
            return fail(PrecheckMaterialError(422, "no_files", "至少选择一个材料文件"))
        if len(files) > 5:
            return fail(PrecheckMaterialError(422, "too_many_files", "单份材料最多 5 个文件"))
        payload = []
        for upload in files:
            name = upload.filename or "material.txt"
            data = await upload.read(32 * 1024 * 1024 + 1)
            payload.append((name, data))
        try:
            return get_service().upload_material(payload)
        except PrecheckMaterialError as exc:
            return fail(exc)

    @router.get("")
    def list_materials(limit: int = 50):
        return get_service().list_materials(max(1, min(limit, 100)))

    @router.get("/{material_id}")
    def get_material(material_id: str):
        try:
            return get_service().get_material(material_id)
        except PrecheckMaterialError as exc:
            return fail(exc)

    return router
