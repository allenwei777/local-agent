"""SQLite persistence for Aim 3 material review tasks and drafts."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS precheck_reviews (
  id TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  payload TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_time(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class PrecheckReviewRepository:
    def __init__(self, path: Path):
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(precheck_reviews)")}
        if "updated_at" not in columns:
            conn.execute("ALTER TABLE precheck_reviews ADD COLUMN updated_at TEXT")
        if "archived_at" not in columns:
            conn.execute("ALTER TABLE precheck_reviews ADD COLUMN archived_at TEXT")
        conn.commit()
        return conn

    @staticmethod
    def _normalize(payload: dict) -> dict:
        payload.setdefault("updated_at", payload.get("created_at"))
        payload.setdefault("archived", False)
        payload.setdefault("archived_at", None)
        return payload

    def _summary(self, payload: dict) -> dict:
        draft = payload.get("draft") or {}
        confirmation = payload.get("confirmation") or {}
        error = payload.get("error") or {}
        return {
            "review_id": payload["review_id"],
            "status": payload.get("status"),
            "created_at": payload.get("created_at"),
            "updated_at": payload.get("updated_at"),
            "archived": bool(payload.get("archived")),
            "archived_at": payload.get("archived_at"),
            "material_id": payload.get("material_id"),
            "rule_set_id": payload.get("rule_set_id"),
            "rule_set_version": payload.get("rule_set_version"),
            "event": payload.get("event"),
            "applicant": payload.get("applicant"),
            "draft_id": draft.get("draft_id"),
            "blocking": draft.get("blocking", []),
            "missing_evidence": draft.get("missing_evidence", []),
            "confirmed_at": confirmation.get("confirmed_at"),
            "error_code": error.get("code"),
            "error_message": error.get("message"),
            "retry_count": payload.get("retry_count", 0),
        }

    def create(self, payload: dict) -> dict:
        payload = self._normalize(payload)
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_reviews (id, status, created_at, updated_at, archived_at, payload) "
                "VALUES (?,?,?,?,?,?)",
                (payload["review_id"], payload["status"], payload["created_at"],
                 payload.get("updated_at"), payload.get("archived_at"),
                 json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
            )
        return payload

    def save(self, payload: dict, *, guard_not_cancelled: bool = False) -> dict | None:
        payload = self._normalize(payload)
        if not payload.get("updated_at"):
            payload["updated_at"] = _now()
        with closing(self.connect()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                if guard_not_cancelled:
                    row = conn.execute(
                        "SELECT status FROM precheck_reviews WHERE id=?", (payload["review_id"],)
                    ).fetchone()
                    if row is not None and row["status"] == "cancelled" and payload["status"] != "cancelled":
                        conn.rollback()
                        return None
                conn.execute(
                    "UPDATE precheck_reviews SET status=?, updated_at=?, archived_at=?, payload=? WHERE id=?",
                    (payload["status"], payload.get("updated_at"), payload.get("archived_at"),
                     json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                     payload["review_id"]),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return payload

    def get(self, review_id: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT payload FROM precheck_reviews WHERE id=?", (review_id,)
            ).fetchone()
        if not row:
            return None
        return self._normalize(json.loads(row["payload"]))

    def list_all(self) -> list[dict]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT payload FROM precheck_reviews ORDER BY updated_at DESC, created_at DESC, rowid DESC"
            ).fetchall()
        return [self._normalize(json.loads(row["payload"])) for row in rows]

    def list_reviews(self, limit: int = 50, *, include_archived: bool = False) -> list[dict]:
        rows = self.list_all()
        if not include_archived:
            rows = [row for row in rows if not row.get("archived")]
        return [self._summary(row) for row in rows[:limit]]

    def claim_run(self, review_id: str, run_token: str, now: str,
                  allowed_statuses=("pending", "failed", "cancelled")) -> tuple[dict | None, str]:
        with closing(self.connect()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT payload FROM precheck_reviews WHERE id=?", (review_id,)
                ).fetchone()
                if not row:
                    conn.rollback()
                    return None, "not_found"
                payload = self._normalize(json.loads(row["payload"]))
                if payload["status"] not in allowed_statuses:
                    conn.rollback()
                    return payload, "already_running" if payload["status"] == "running" else "not_retryable"
                payload["status"] = "running"
                payload["run_token"] = run_token
                payload["updated_at"] = now
                payload.pop("cancel_requested", None)
                payload.pop("cancelled_at", None)
                conn.execute(
                    "UPDATE precheck_reviews SET status=?, updated_at=?, archived_at=?, payload=? WHERE id=?",
                    (payload["status"], payload.get("updated_at"), payload.get("archived_at"),
                     json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                     review_id),
                )
                conn.commit()
                return payload, "claimed"
            except Exception:
                conn.rollback()
                raise

    def cancel(self, review_id: str, now: str) -> tuple[dict | None, str]:
        with closing(self.connect()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT payload FROM precheck_reviews WHERE id=?", (review_id,)
                ).fetchone()
                if not row:
                    conn.rollback()
                    return None, "not_found"
                payload = self._normalize(json.loads(row["payload"]))
                if payload["status"] == "cancelled":
                    conn.rollback()
                    return payload, "already_cancelled"
                if payload["status"] not in ("pending", "running"):
                    conn.rollback()
                    return payload, "not_cancellable"
                payload["status"] = "cancelled"
                payload["cancel_requested"] = True
                payload["cancelled_at"] = now
                payload["updated_at"] = now
                for step in (payload.get("steps") or {}).values():
                    if step.get("status") == "running":
                        step["status"] = "cancelled"
                        step.pop("error", None)
                conn.execute(
                    "UPDATE precheck_reviews SET status=?, updated_at=?, archived_at=?, payload=? WHERE id=?",
                    (payload["status"], payload.get("updated_at"), payload.get("archived_at"),
                     json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                     review_id),
                )
                conn.commit()
                return payload, "cancelled"
            except Exception:
                conn.rollback()
                raise

    def mark_interrupted(self, review_id: str, now: str, message: str) -> tuple[dict | None, bool]:
        with closing(self.connect()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT payload FROM precheck_reviews WHERE id=?", (review_id,)
                ).fetchone()
                if not row:
                    conn.rollback()
                    return None, False
                payload = self._normalize(json.loads(row["payload"]))
                if payload["status"] != "running":
                    conn.rollback()
                    return payload, False
                payload["status"] = "failed"
                payload["error"] = {"code": "interrupted", "message": message}
                payload["updated_at"] = now
                for step in (payload.get("steps") or {}).values():
                    if step.get("status") == "running":
                        step["status"] = "failed"
                        step["error"] = "interrupted"
                conn.execute(
                    "UPDATE precheck_reviews SET status=?, updated_at=?, archived_at=?, payload=? WHERE id=?",
                    (payload["status"], payload.get("updated_at"), payload.get("archived_at"),
                     json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                     review_id),
                )
                conn.commit()
                return payload, True
            except Exception:
                conn.rollback()
                raise

    def archive(self, review_id: str, now: str, archived: bool = True) -> tuple[dict | None, str]:
        with closing(self.connect()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT payload FROM precheck_reviews WHERE id=?", (review_id,)
                ).fetchone()
                if not row:
                    conn.rollback()
                    return None, "not_found"
                payload = self._normalize(json.loads(row["payload"]))
                if payload["status"] == "running":
                    conn.rollback()
                    return payload, "running"
                if bool(payload.get("archived")) == archived:
                    conn.rollback()
                    return payload, "unchanged"
                payload["archived"] = archived
                payload["archived_at"] = now if archived else None
                payload["updated_at"] = now
                conn.execute(
                    "UPDATE precheck_reviews SET status=?, updated_at=?, archived_at=?, payload=? WHERE id=?",
                    (payload["status"], payload.get("updated_at"), payload.get("archived_at"),
                     json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                     review_id),
                )
                conn.commit()
                return payload, "archived" if archived else "unarchived"
            except Exception:
                conn.rollback()
                raise

    def delete(self, review_id: str) -> tuple[dict | None, str]:
        with closing(self.connect()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT payload FROM precheck_reviews WHERE id=?", (review_id,)
                ).fetchone()
                if not row:
                    conn.rollback()
                    return None, "not_found"
                payload = self._normalize(json.loads(row["payload"]))
                if payload["status"] == "running":
                    conn.rollback()
                    return payload, "running"
                conn.execute("DELETE FROM precheck_reviews WHERE id=?", (review_id,))
                conn.commit()
                return payload, "deleted"
            except Exception:
                conn.rollback()
                raise

    def cleanup(self, cutoff_iso: str, *, dry_run: bool = False, now: str | None = None) -> list[str]:
        cutoff = _parse_time(cutoff_iso)
        eligible: list[str] = []
        for payload in self.list_all():
            status = payload.get("status")
            if status not in ("failed", "cancelled") and not payload.get("archived"):
                continue
            if _parse_time(payload.get("updated_at") or payload.get("created_at")) >= cutoff:
                continue
            eligible.append(payload["review_id"])
        if dry_run or not eligible:
            return eligible
        with closing(self.connect()) as conn, conn:
            for review_id in eligible:
                conn.execute("DELETE FROM precheck_reviews WHERE id=?", (review_id,))
        return eligible
