"""Chat image attachments: local upload, retrieval, and vision model inputs."""

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from app.images import MAX_IMAGE_BYTES, ImageError

router = APIRouter(prefix="/api/images", tags=["images"])


@router.post("")
async def upload_image(request: Request, file: Annotated[UploadFile, File()]):
    data = await file.read(MAX_IMAGE_BYTES + 1)
    try:
        return request.app.state.chat_image_store.save(
            file.filename or "image", data
        )
    except ImageError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{image_id}")
async def get_image(image_id: str, request: Request):
    try:
        path, mime = request.app.state.chat_image_store.path(image_id)
    except KeyError as exc:
        raise HTTPException(404, "Image not found") from exc
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})
