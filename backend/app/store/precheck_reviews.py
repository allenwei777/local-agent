"""SQLite persistence for Aim 3 material review drafts."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS precheck_reviews (
  id TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  payload TEXT NOT NULL
);
"""


class PrecheckReviewRepository:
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
                "INSERT INTO precheck_reviews VALUES (?,?,?,?)",
                (payload["review_id"], payload["status"], payload["created_at"],
                 json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
            )
        return payload

    def save(self, payload: dict) -> dict:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "UPDATE precheck_reviews SET status=?, payload=? WHERE id=?",
                (payload["status"],
                 json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                 payload["review_id"]),
            )
        return payload

    def get(self, review_id: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT payload FROM precheck_reviews WHERE id=?", (review_id,)
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def list_reviews(self, limit: int = 50) -> list[dict]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT id, status, created_at, payload FROM precheck_reviews "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        results = []
        for row in rows:
            payload = json.loads(row["payload"])
            draft = payload.get("draft") or {}
            results.append({
                "review_id": row["id"],
                "status": row["status"],
                "created_at": row["created_at"],
                "material_id": payload.get("material_id"),
                "rule_set_id": payload.get("rule_set_id"),
                "rule_set_version": payload.get("rule_set_version"),
                "event": payload.get("event"),
                "applicant": payload.get("applicant"),
                "draft_id": draft.get("draft_id"),
                "blocking": draft.get("blocking", []),
            })
        return results
