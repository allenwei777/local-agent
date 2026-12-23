"""Aim 3 Step 3: upload, extract and locate text blocks from material files."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from app.config import Settings
from app.ingest.file_text import extract_text
from app.precheck_contract import MAX_FILES, MAX_MATERIAL_FILE_CHARS
from app.store.precheck_materials import PrecheckMaterialRepository

MAX_UPLOAD_FILE_BYTES = 32 * 1024 * 1024
MAX_BLOCKS_PER_FILE = 500
MAX_BLOCK_CHARS = 1000
PAGE_HEADING = re.compile(r"^\s*#{1,6}\s*(?:第\s*(\d+)\s*页|幻灯片\s*(\d+))\s*$")


class PrecheckMaterialError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_blocks(file_id: str, text: str) -> list[dict]:
    """Build bounded, line-addressed blocks from extracted Markdown-ish text."""
    lines = text.splitlines()
    blocks: list[dict] = []
    current: dict | None = None
    page: int | None = None

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        block = {
            "block_id": f"{file_id}:B{len(blocks) + 1}",
            "file_id": file_id,
            "start_line": current["start_line"],
            "end_line": current["end_line"],
            "text": "\n".join(current["lines"]),
        }
        if current["page"] is not None:
            block["page"] = current["page"]
        blocks.append(block)
        current = None

    def append_line(index: int, line: str) -> None:
        nonlocal current
        if current is None:
            current = {"start_line": index, "end_line": index, "lines": [line],
                       "page": page, "chars": len(line)}
            return
        if current["chars"] + len(line) + 1 > MAX_BLOCK_CHARS:
            flush()
            append_line(index, line)
            return
        current["end_line"] = index
        current["lines"].append(line)
        current["chars"] += len(line) + 1

    for index, line in enumerate(lines, 1):
        match = PAGE_HEADING.match(line)
        if match:
            page = int(match.group(1) or match.group(2))
            append_line(index, line)
        elif not line.strip():
            flush()
        else:
            append_line(index, line)
    flush()
    if len(blocks) > MAX_BLOCKS_PER_FILE:
        raise PrecheckMaterialError(
            422, "too_many_blocks", f"文件文本块超过 {MAX_BLOCKS_PER_FILE} 个，请拆分后上传"
        )
    return blocks


class PrecheckMaterialService:
    def __init__(self, repo: PrecheckMaterialRepository, settings: Settings | None = None):
        self.repo = repo
        self.settings = settings

    def upload_material(self, files: Iterable[tuple[str, bytes]]) -> dict:
        items = list(files)
        if not items:
            raise PrecheckMaterialError(422, "no_files", "至少选择一个材料文件")
        if len(items) > MAX_FILES:
            raise PrecheckMaterialError(422, "too_many_files", f"单份材料最多 {MAX_FILES} 个文件")
        max_bytes = (self.settings.max_document_bytes if self.settings else MAX_UPLOAD_FILE_BYTES)
        if max_bytes:
            max_bytes = min(max_bytes, MAX_UPLOAD_FILE_BYTES)
        records = []
        for index, (raw_name, data) in enumerate(items, 1):
            name = Path(raw_name or "").name or f"file-{index}.txt"
            suffix = Path(name).suffix.lower()
            if len(data) > max_bytes:
                raise PrecheckMaterialError(413, "file_too_large", f"文件 {name} 超过上传大小上限")
            if not data:
                raise PrecheckMaterialError(400, "empty_file", f"文件 {name} 内容为空")
            try:
                text = extract_text(name, data)
            except (ValueError, UnicodeError) as exc:
                raise PrecheckMaterialError(400, "invalid_file", f"文件 {name} 无法解析：{exc}") from exc
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            if len(text) > MAX_MATERIAL_FILE_CHARS:
                raise PrecheckMaterialError(
                    422, "file_too_long",
                    f"文件 {name} 提取文本 {len(text)} 字，超过单文件 {MAX_MATERIAL_FILE_CHARS} 字上限",
                )
            file_id = f"F{index}"
            blocks = build_blocks(file_id, text)
            records.append({
                "file_id": file_id,
                "name": name,
                "suffix": suffix,
                "size_bytes": len(data),
                "char_count": len(text),
                "text": text,
                "blocks": blocks,
            })

        normalized = [(item["name"], item["text"]) for item in records]
        fingerprint = hashlib.sha256(
            json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        existing = self.repo.get_by_fingerprint(fingerprint)
        if existing is not None:
            return existing
        material_id = fingerprint[:32]
        payload = {
            "material_id": material_id,
            "fingerprint_sha256": fingerprint,
            "created_at": _now(),
            "files": records,
            "blocks": [block for item in records for block in item["blocks"]],
            "total_chars": sum(item["char_count"] for item in records),
        }
        return self.repo.create(payload)

    def get_material(self, material_id: str) -> dict:
        material = self.repo.get(material_id)
        if material is None:
            raise PrecheckMaterialError(404, "not_found", "没有找到该材料")
        return material

    def list_materials(self, limit: int = 50) -> dict:
        rows = self.repo.list_materials(limit)
        return {"materials": [
            {
                "material_id": row["id"],
                "created_at": row["created_at"],
                "file_count": row["file_count"],
                "total_chars": row["total_chars"],
            }
            for row in rows
        ]}
