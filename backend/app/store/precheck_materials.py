"""SQLite persistence for Aim 3 uploaded precheck materials and source blocks."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS precheck_materials (
  id TEXT PRIMARY KEY,
  fingerprint_sha256 TEXT NOT NULL UNIQUE,
  payload TEXT NOT NULL,
  file_count INTEGER NOT NULL,
  total_chars INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
"""


class PrecheckMaterialRepository:
    def __init__(self, path: Path):
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        conn.commit()
        return conn

    def create(self, payload: dict) -> dict:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_materials VALUES (?,?,?,?,?,?)",
                (payload["material_id"], payload["fingerprint_sha256"],
                 json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                 len(payload["files"]), payload["total_chars"], payload["created_at"]),
            )
        return self.get(payload["material_id"])

    def get(self, material_id: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT payload FROM precheck_materials WHERE id=?", (material_id,)
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def get_by_fingerprint(self, fingerprint: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT payload FROM precheck_materials WHERE fingerprint_sha256=?",
                (fingerprint,),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def list_materials(self, limit: int = 50) -> list[dict]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT id, file_count, total_chars, created_at FROM precheck_materials "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]
