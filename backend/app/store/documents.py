"""SQLite document/chunk source of truth with Chinese-aware lexical search."""

import json
import re
import sqlite3

from app.store.chats import now


def terms(text: str) -> str:
    result = re.findall(r"[a-zA-Z0-9_]+", text.lower())
    for word in re.findall(r"[\u4e00-\u9fff]+", text):
        result.extend(word[i : i + 2] for i in range(max(1, len(word) - 1)))
    return " ".join(result)


class DocumentRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def add(
        self,
        key: str,
        title: str,
        filename: str,
        digest: str,
        size: int,
        segments: list,
        chunks: list,
        *,
        char_count: int = 0,
        source_names: list[str] | None = None,
    ) -> None:
        timestamp = now()
        with self.conn:
            self.conn.execute(
                "INSERT INTO documents (document_id,title,source_path,created_at,updated_at,"
                "content_hash,byte_size,char_count,segment_count,source_names) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    title,
                    filename,
                    timestamp,
                    timestamp,
                    digest,
                    size,
                    char_count,
                    len(segments),
                    json.dumps(source_names or [], ensure_ascii=False),
                ),
            )
            for segment in segments:
                self.conn.execute(
                    "INSERT INTO segments (segment_id,document_id,ordinal,title,start_line,"
                    "end_line,char_count,chunk_start_order,chunk_end_order,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        segment.segment_id,
                        key,
                        segment.ordinal,
                        segment.title,
                        segment.start_line,
                        segment.end_line,
                        segment.char_count,
                        segment.chunk_start_order,
                        segment.chunk_end_order,
                        timestamp,
                    ),
                )
            for c in chunks:
                self.conn.execute(
                    'INSERT INTO chunks (chunk_id,document_id,heading,text,"order",start_line,'
                    "end_line,segment_id) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        c.chunk_id,
                        key,
                        c.heading,
                        c.text,
                        c.order,
                        c.start_line,
                        c.end_line,
                        c.segment_id,
                    ),
                )
                self.conn.execute(
                    "INSERT INTO chunks_fts VALUES (?,?)", (c.chunk_id, terms(c.text))
                )

    def list_all(self) -> list[dict]:
        return [
            dict(row)
            for row in self.conn.execute(
                "SELECT d.*, (SELECT count(*) FROM chunks c WHERE c.document_id=d.document_id) chunk_count "
                "FROM documents d ORDER BY d.updated_at DESC"
            )
        ]

    def get(self, key: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM documents WHERE document_id=?", (key,)).fetchone()
        return dict(row) if row else None

    def chunks(self, key: str) -> list[dict]:
        return [
            dict(row)
            for row in self.conn.execute(
                'SELECT * FROM chunks WHERE document_id=? ORDER BY "order"', (key,)
            )
        ]

    def chunks_page(self, key: str, offset: int, limit: int) -> list[dict]:
        return [
            dict(row)
            for row in self.conn.execute(
                'SELECT * FROM chunks WHERE document_id=? ORDER BY "order" LIMIT ? OFFSET ?',
                (key, limit, offset),
            )
        ]

    def chunk_count(self, key: str) -> int:
        row = self.conn.execute(
            "SELECT count(*) FROM chunks WHERE document_id=?", (key,)
        ).fetchone()
        return int(row[0]) if row else 0

    def chunk(self, key: str, chunk_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM chunks WHERE document_id=? AND chunk_id=?", (key, chunk_id)
        ).fetchone()
        return dict(row) if row else None

    def chunks_window(self, key: str, start_order: int, end_order: int) -> list[dict]:
        return [
            dict(row)
            for row in self.conn.execute(
                'SELECT * FROM chunks WHERE document_id=? AND "order">=? AND "order"<=? '
                'ORDER BY "order"',
                (key, start_order, end_order),
            )
        ]

    def segments(self, key: str) -> list[dict]:
        return [
            dict(row)
            for row in self.conn.execute(
                "SELECT * FROM segments WHERE document_id=? ORDER BY ordinal", (key,)
            )
        ]

    def segment(self, key: str, segment_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM segments WHERE document_id=? AND segment_id=?", (key, segment_id)
        ).fetchone()
        return dict(row) if row else None

    def ready_ids(self) -> list[str]:
        return [
            row[0]
            for row in self.conn.execute("SELECT document_id FROM documents WHERE status='ready'")
        ]

    def status(
        self,
        key: str,
        status: str,
        progress: int | None = None,
        error: str | None = None,
    ):
        with self.conn:
            if progress is None:
                self.conn.execute(
                    "UPDATE documents SET status=?,error=?,updated_at=? WHERE document_id=?",
                    (status, error, now(), key),
                )
            else:
                self.conn.execute(
                    "UPDATE documents SET status=?,indexed_chunks=?,error=?,updated_at=? "
                    "WHERE document_id=?",
                    (status, progress, error, now(), key),
                )

    def rename(self, key: str, title: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE documents SET title=?,updated_at=? WHERE document_id=?",
                (title, now(), key),
            )

    def delete(self, key: str):
        with self.conn:
            for c in self.chunks(key):
                self.conn.execute("DELETE FROM chunks_fts WHERE chunk_id=?", (c["chunk_id"],))
            self.conn.execute("DELETE FROM segments WHERE document_id=?", (key,))
            self.conn.execute("DELETE FROM documents WHERE document_id=?", (key,))

    def lexical(
        self, query: str, limit: int, document_ids: list[str] | None = None
    ) -> list[dict]:
        tokens = list(dict.fromkeys(terms(query).split()))[:64]
        if not tokens:
            return []
        if document_ids is not None and not document_ids:
            return []
        expression = " OR ".join('"' + t + '"' for t in tokens)
        sql = (
            "SELECT c.*,d.title document_title FROM chunks_fts f JOIN chunks c ON f.chunk_id=c.chunk_id "
            "JOIN documents d ON c.document_id=d.document_id WHERE chunks_fts MATCH ? AND d.status='ready'"
        )
        params: list = [expression]
        if document_ids is not None:
            placeholders = ",".join("?" for _ in document_ids)
            sql += f" AND c.document_id IN ({placeholders})"
            params.extend(document_ids)
        sql += " ORDER BY bm25(chunks_fts) LIMIT ?"
        params.append(limit)
        return [dict(row) for row in self.conn.execute(sql, params)]
