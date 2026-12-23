"""Bounded local indexing queue and hybrid retrieval orchestration."""

import asyncio
import hashlib
import re
import uuid
from pathlib import Path

from app.ingest.file_text import SUPPORTED_EXTENSIONS, SUPPORTED_LABEL, extract_text
from app.ingest.segments import chunk_segments, segment_document


class KnowledgeService:
    def __init__(self, settings, repository, vector_store, embedding):
        self.settings, self.repo, self.store, self.embedding = (
            settings,
            repository,
            vector_store,
            embedding,
        )
        self.queue = asyncio.Queue(maxsize=32)
        self.worker = None
        self.operation = asyncio.Lock()
        self.files = settings.data_dir / "files"
        self.files.mkdir(parents=True, exist_ok=True)

    async def start(self):
        self.worker = asyncio.create_task(self._work())
        for doc in self.repo.list_all():
            if doc["status"] == "pending":
                await self.queue.put(doc["document_id"])

    async def stop(self):
        self.worker.cancel()
        try:
            await self.worker
        except asyncio.CancelledError:
            pass

    def _validate_file(self, filename: str, data: bytes) -> None:
        if Path(filename).suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"暂不支持该文件类型（支持 {SUPPORTED_LABEL}）")
        if not data or len(data) > self.settings.max_document_bytes:
            raise ValueError("Document must be nonempty and within the configured size limit")

    def _duplicate(self, digest: str) -> dict | None:
        for doc in self.repo.list_all():
            if doc["content_hash"] == digest:
                return doc
        return None

    async def ingest(self, filename: str, data: bytes, *, title=None, segment_pattern=None):
        self._validate_file(filename, data)
        text = extract_text(filename, data)
        if not text.strip() or "\x00" in text:
            raise ValueError("Invalid text document")
        digest = hashlib.sha256(data).hexdigest()
        existing = self._duplicate(digest)
        if existing:
            return existing
        name = Path(filename).name
        return await self._store_text(
            text,
            filename=name,
            digest=digest,
            source_names=[name],
            title=title,
            segment_pattern=segment_pattern,
        )

    async def ingest_batch(
        self,
        files: list[tuple[str, bytes]],
        *,
        title: str | None = None,
        segment_pattern: str | None = None,
    ):
        """Merge several uploaded files into one logical document.

        Each file becomes a Markdown heading, so the filename is also the
        segment title used by summaries and citations.
        """
        if not files:
            raise ValueError("No documents selected")
        if self.queue.full():
            raise ValueError("Index queue full; wait for current documents")
        limit = self.settings.max_document_bytes
        names: list[str] = []
        parts: list[str] = []
        total = 0
        for filename, data in files:
            self._validate_file(filename, data)
            text = extract_text(filename, data)
            if not text.strip() or "\x00" in text:
                raise ValueError("Invalid text document")
            total += len(data)
            if total > limit:
                raise ValueError("Combined document exceeds the configured size limit")
            name = Path(filename).name
            stem = " ".join(Path(name).stem.split())[:200] or "document"
            names.append(name)
            parts.append(f"# {stem}\n\n{text.strip()}\n\n")
        combined = "".join(parts)
        if len(combined.encode("utf-8")) > limit:
            raise ValueError("Combined document exceeds the configured size limit")
        digest = hashlib.sha256(combined.encode("utf-8")).hexdigest()
        existing = self._duplicate(digest)
        if existing:
            return existing
        return await self._store_text(
            combined,
            filename=names[0],
            digest=digest,
            source_names=names,
            title=title or Path(names[0]).stem,
            segment_pattern=segment_pattern,
        )

    async def _store_text(
        self,
        text: str,
        *,
        filename: str,
        digest: str,
        source_names: list[str],
        title: str | None,
        segment_pattern: str | None,
    ):
        if self.queue.full():
            raise ValueError("Index queue full; wait for current documents")
        key = uuid.uuid4().hex
        segments = segment_document(text, document_id=key, pattern=segment_pattern)
        if not segments:
            raise ValueError("Invalid text document")
        chunks = chunk_segments(
            segments,
            chunk_size=self.settings.chunk_size,
            overlap=self.settings.chunk_overlap,
            document_id=key,
        )
        if not chunks:
            raise ValueError("Invalid text document")
        title = title.strip()[:200] if title and title.strip() else None
        if not title:
            match = re.search(r"^#\s+(.+)$", text, re.M)
            title = match[1][:200] if match else Path(filename).name[:200]
        path = self.files / (key + ".md")
        path.write_text(text)
        self.repo.add(
            key,
            title,
            filename,
            digest,
            len(text.encode("utf-8")),
            segments,
            chunks,
            char_count=len(text),
            source_names=source_names,
        )
        await self.queue.put(key)
        return self.repo.get(key)

    async def rename(self, key: str, title: str) -> None:
        async with self.operation:
            if not self.repo.get(key):
                raise KeyError(key)
            self.repo.rename(key, title)

    async def reindex(self, key):
        doc = self.repo.get(key)
        if not doc:
            raise KeyError(key)
        if doc["status"] in {"pending", "indexing"}:
            raise ValueError("Document is already queued or indexing")
        if self.queue.full():
            raise ValueError("Index queue full")
        self.repo.status(key, "pending", 0)
        await self.queue.put(key)

    async def _work(self):
        while True:
            key = await self.queue.get()
            try:
                async with self.operation:
                    doc = self.repo.get(key)
                    if not doc:
                        continue
                    chunks = self.repo.chunks(key)
                    indexed = min(int(doc.get("indexed_chunks") or 0), len(chunks))
                    self.repo.status(key, "indexing", indexed)
                    if indexed == 0:
                        # Reindex starts from zero; a resumed run keeps prior batches.
                        await self.store.delete_document(key)
                    for start in range(indexed, len(chunks), 8):
                        batch = chunks[start : start + 8]
                        vectors = await self.embedding.aembed([c["text"] for c in batch])
                        if len(vectors) != len(batch):
                            raise ValueError("Embedding count mismatch")
                        await self.store.append(
                            document_id=key, chunks=batch, vectors=vectors
                        )
                        self.repo.status(key, "indexing", start + len(batch))
                    self.repo.status(key, "ready", len(chunks))
            except asyncio.CancelledError:
                doc = self.repo.get(key)
                progress = int(doc["indexed_chunks"] or 0) if doc else 0
                self.repo.status(key, "pending", progress)
                raise
            except Exception:
                self.repo.status(
                    key, "error", error="Index failed. Check local embedding model and retry."
                )
            finally:
                self.queue.task_done()

    async def delete(self, key):
        async with self.operation:
            if not self.repo.get(key):
                raise KeyError(key)
            # Hide from all retrieval before touching the secondary index.
            self.repo.status(key, "deleting")
            await self.store.delete_document(key)
            self.repo.delete(key)
            (self.files / (key + ".md")).unlink(missing_ok=True)

    def preview(self, key):
        doc = self.repo.get(key)
        if not doc:
            raise KeyError(key)
        return {
            "document": doc,
            "content": (self.files / (key + ".md")).read_text(),
            "chunks": self.repo.chunks(key),
        }

    def preview_page(self, key: str, offset: int = 0, limit: int = 20):
        doc = self.repo.get(key)
        if not doc:
            raise KeyError(key)
        offset = max(0, offset)
        limit = max(1, min(limit, 100))
        return {
            "document": doc,
            "segments": self.repo.segments(key),
            "chunks": self.repo.chunks_page(key, offset, limit),
            "offset": offset,
            "limit": limit,
            "chunk_total": self.repo.chunk_count(key),
        }

    def chunk_window(self, key: str, chunk_id: str):
        doc = self.repo.get(key)
        if not doc:
            raise KeyError(key)
        chunk = self.repo.chunk(key, chunk_id)
        if not chunk:
            raise KeyError(chunk_id)
        order = chunk["order"]
        segment = (
            self.repo.segment(key, chunk["segment_id"])
            if chunk.get("segment_id")
            else None
        )
        return {
            "document": doc,
            "segment": segment,
            "segments": self.repo.segments(key),
            "chunks": self.repo.chunks_window(key, max(0, order - 2), order + 2),
            "chunk_total": self.repo.chunk_count(key),
            "target_chunk_id": chunk_id,
        }

    async def search(
        self,
        query: str,
        top_k=6,
        document_ids: list[str] | None = None,
        max_distance: float | None = None,
    ):
        ready = self.repo.ready_ids()
        if document_ids is not None:
            allowed = set(document_ids)
            ready = [key for key in ready if key in allowed]
        if not ready:
            return []
        vector = (await self.embedding.aembed([query]))[0]
        semantic = await self.store.search(
            vector, top_k=top_k * 3, accessible_document_ids=ready
        )
        if max_distance is not None:
            semantic = [
                row
                for row in semantic
                if float(row.get("_distance", 0.0)) <= max_distance
            ]
        lexical = self.repo.lexical(
            query, top_k * 3, document_ids=ready if document_ids is not None else None
        )
        scores = {}
        for rows in (semantic, lexical):
            for rank, row in enumerate(rows):
                key = row["chunk_id"]
                scores[key] = scores.get(key, 0) + 1 / (60 + rank + 1)
        ordered = sorted(scores, key=scores.get, reverse=True)[:top_k]
        result = []
        for key in ordered:
            row = self.repo.conn.execute(
                "SELECT c.*,d.title document_title FROM chunks c JOIN documents d ON c.document_id=d.document_id WHERE c.chunk_id=? AND d.status='ready'",
                (key,),
            ).fetchone()
            if row:
                result.append({**dict(row), "score": scores[key]})
        return result
