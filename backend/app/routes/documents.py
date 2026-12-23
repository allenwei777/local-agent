"""Local document management. IDs are UUIDs, never user filesystem paths."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

router = APIRouter(tags=["knowledge"])


def service(request):
    return request.app.state.knowledge


def valid(key):
    import re

    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise HTTPException(404, "Document not found")


def optional(value: str | None) -> str | None:
    return value if value and value.strip() else None


@router.get("/api/documents")
async def list_documents(request: Request):
    return {"documents": service(request).repo.list_all()}


@router.post("/api/documents")
async def ingest_document(
    request: Request,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form()] = None,
    segment_pattern: Annotated[str | None, Form()] = None,
):
    limit = service(request).settings.max_document_bytes
    data = await file.read(limit + 1)
    try:
        return await service(request).ingest(
            file.filename or "document.md",
            data,
            title=optional(title),
            segment_pattern=optional(segment_pattern),
        )
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/documents/batch")
async def ingest_documents(
    request: Request,
    files: Annotated[list[UploadFile], File()],
    merge: Annotated[bool, Form()] = True,
    title: Annotated[str | None, Form()] = None,
    segment_pattern: Annotated[str | None, Form()] = None,
):
    if not files:
        raise HTTPException(400, "No documents selected")
    limit = service(request).settings.max_document_bytes
    payloads: list[tuple[str, bytes]] = []
    total = 0
    for upload in files:
        data = await upload.read(limit + 1)
        total += len(data)
        if merge and total > limit:
            raise HTTPException(400, "Combined document exceeds the configured size limit")
        payloads.append((upload.filename or "document.md", data))
    knowledge = service(request)
    try:
        if merge:
            document = await knowledge.ingest_batch(
                payloads,
                title=optional(title),
                segment_pattern=optional(segment_pattern),
            )
            return {"documents": [document]}
        documents = [
            await knowledge.ingest(
                name,
                data,
                title=optional(title),
                segment_pattern=optional(segment_pattern),
            )
            for name, data in payloads
        ]
        return {"documents": documents}
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/api/documents/{key}")
async def preview(
    key: str,
    request: Request,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    valid(key)
    try:
        return service(request).preview_page(key, offset, limit)
    except KeyError as exc:
        raise HTTPException(404, "Document not found") from exc


@router.get("/api/documents/{key}/chunks/{chunk_id}")
async def chunk_window(key: str, chunk_id: str, request: Request):
    valid(key)
    try:
        return service(request).chunk_window(key, chunk_id)
    except KeyError as exc:
        raise HTTPException(404, "Document or chunk not found") from exc


class RenameDocument(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.patch("/api/documents/{key}")
async def rename_document(key: str, body: RenameDocument, request: Request):
    valid(key)
    title = body.title.strip()
    if not title:
        raise HTTPException(400, "Title cannot be empty")
    try:
        await service(request).rename(key, title)
        return {"updated": key, "title": title}
    except KeyError as exc:
        raise HTTPException(404, "Document not found") from exc


@router.post("/api/documents/{key}/reindex")
async def reindex(key: str, request: Request):
    valid(key)
    try:
        await service(request).reindex(key)
        return {"queued": key}
    except KeyError as exc:
        raise HTTPException(404, "Document not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/api/documents/{key}")
async def delete(key: str, request: Request):
    valid(key)
    try:
        await service(request).delete(key)
        return {"deleted": key}
    except KeyError as exc:
        raise HTTPException(404, "Document not found") from exc


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=6, ge=1, le=12)


@router.post("/api/knowledge/search")
async def search(request: Request, body: SearchRequest):
    try:
        return {"chunks": await service(request).search(body.query, body.top_k)}
    except Exception as exc:
        raise HTTPException(503, "Local search unavailable; check embedding model") from exc
