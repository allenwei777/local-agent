"""Local image attachment store for vision-capable chat models."""

from __future__ import annotations

import base64
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGES_PER_MESSAGE = 6
_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class ImageError(ValueError):
    """User-facing image validation error."""


def detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _extension(mime: str) -> str:
    return {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ImageMeta:
    image_id: str
    filename: str
    mime: str
    byte_size: int
    url: str
    created_at: str


class ImageStore:
    def __init__(self, conn: sqlite3.Connection, settings: Settings) -> None:
        self._conn = conn
        self._dir = settings.data_dir / "images"
        self._dir.mkdir(parents=True, exist_ok=True)

    def _row(self, row: sqlite3.Row) -> dict:
        return {
            "image_id": row["image_id"],
            "filename": row["filename"],
            "mime": row["mime"],
            "byte_size": row["byte_size"],
            "created_at": row["created_at"],
            "url": f"/api/images/{row['image_id']}",
        }

    def save(self, filename: str, data: bytes) -> dict:
        if not data:
            raise ImageError("图片不能为空")
        if len(data) > MAX_IMAGE_BYTES:
            raise ImageError("单张图片不能超过 8MB")
        mime = detect_image_mime(data)
        if mime is None:
            raise ImageError("仅支持 PNG、JPEG、WebP 图片")
        image_id = uuid.uuid4().hex
        target = self._dir / f"{image_id}.{_extension(mime)}"
        target.write_bytes(data)
        timestamp = _now()
        try:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO images (image_id,filename,mime,byte_size,created_at) VALUES (?,?,?,?,?)",
                    (image_id, (filename or "image")[:255], mime, len(data), timestamp),
                )
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return self.get(image_id)

    def get(self, image_id: str) -> dict:
        if not isinstance(image_id, str) or not _ID_RE.fullmatch(image_id):
            raise KeyError(image_id)
        row = self._conn.execute(
            "SELECT * FROM images WHERE image_id=?", (image_id,)
        ).fetchone()
        if not row:
            raise KeyError(image_id)
        return self._row(row)

    def path(self, image_id: str) -> tuple[Path, str]:
        meta = self.get(image_id)
        path = self._dir / f"{image_id}.{_extension(meta['mime'])}"
        if not path.is_file():
            raise KeyError(image_id)
        return path, meta["mime"]

    def read_base64(self, image_id: str) -> str:
        path, _ = self.path(image_id)
        return base64.b64encode(path.read_bytes()).decode("ascii")

    def base64_many(self, image_ids: list[str]) -> list[str]:
        result = []
        for image_id in image_ids[:MAX_IMAGES_PER_MESSAGE]:
            try:
                result.append(self.read_base64(image_id))
            except KeyError:
                continue
        return result
