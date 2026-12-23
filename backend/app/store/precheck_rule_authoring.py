"""SQLite persistence for conversational precheck rule authoring.

Drafts and chat remain editable in their own database. Published rule-set versions
live in ``precheck-rules.db`` and are immutable once frozen.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS precheck_rule_authoring_sessions (
  id TEXT PRIMARY KEY,
  rule_set_id TEXT NOT NULL UNIQUE,
  domain TEXT NOT NULL DEFAULT 'activity_registration',
  source TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  model TEXT NOT NULL,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS precheck_rule_authoring_messages (
  message_id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS precheck_rule_authoring_revisions (
  session_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  kind TEXT NOT NULL,
  draft TEXT,
  contract TEXT,
  extraction TEXT,
  base_revision INTEGER,
  note TEXT,
  ok INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(session_id, revision)
);
CREATE TABLE IF NOT EXISTS precheck_rule_authoring_publications (
  publication_id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  draft_sha TEXT NOT NULL,
  rule_set_id TEXT NOT NULL,
  version TEXT NOT NULL,
  snapshot_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(session_id, version)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RuleAuthoringRepository:
    def __init__(self, path: Path):
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        columns = {row[1] for row in conn.execute(
            "PRAGMA table_info(precheck_rule_authoring_sessions)"
        )}
        if "domain" not in columns:
            conn.execute(
                "ALTER TABLE precheck_rule_authoring_sessions "
                "ADD COLUMN domain TEXT NOT NULL DEFAULT 'activity_registration'"
            )
        conn.commit()
        return conn

    def recover(self) -> int:
        with closing(self.connect()) as conn, conn:
            cursor = conn.execute(
                "UPDATE precheck_rule_authoring_sessions "
                "SET status='failed', error='interrupted', updated_at=? WHERE status='drafting'",
                (_now(),),
            )
            return cursor.rowcount

    def create_session(self, key: str, rule_set_id: str, domain: str, source: str,
                       title: str, model: str) -> None:
        now = _now()
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_rule_authoring_sessions "
                "(id, rule_set_id, domain, source, title, status, model, error, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,NULL,?,?)",
                (key, rule_set_id, domain, source, title, "chatting", model, now, now),
            )

    def set_status(self, key: str, status: str, error: str | None = None) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "UPDATE precheck_rule_authoring_sessions "
                "SET status=?, error=?, updated_at=? WHERE id=?",
                (status, error, _now(), key),
            )

    def touch_source(self, key: str, source: str) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "UPDATE precheck_rule_authoring_sessions "
                "SET source=?, status='chatting', error=NULL, updated_at=? WHERE id=?",
                (source, _now(), key),
            )

    def update_title(self, key: str, title: str) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "UPDATE precheck_rule_authoring_sessions SET title=?, updated_at=? WHERE id=?",
                (title, _now(), key),
            )

    def add_message(self, key: str, role: str, content: str) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_rule_authoring_messages "
                "(session_id, role, content, created_at) VALUES (?,?,?,?)",
                (key, role, content, _now()),
            )
            conn.execute(
                "UPDATE precheck_rule_authoring_sessions SET updated_at=? WHERE id=?",
                (_now(), key),
            )

    def add_revision(self, key: str, revision: int, kind: str, draft, contract,
                     extraction, base_revision: int | None, note: str | None, ok: bool) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_rule_authoring_revisions VALUES (?,?,?,?,?,?,?,?,?,?)",
                (key, revision, kind,
                 json.dumps(draft, ensure_ascii=False) if draft is not None else None,
                 json.dumps(contract, ensure_ascii=False) if contract is not None else None,
                 json.dumps(extraction, ensure_ascii=False) if extraction is not None else None,
                 base_revision, note, int(ok), _now()),
            )

    def add_publication(self, publication_id: str, key: str, revision: int,
                        draft_sha: str, rule_set_id: str, version: str,
                        snapshot_sha256: str) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_rule_authoring_publications VALUES (?,?,?,?,?,?,?,?)",
                (publication_id, key, revision, draft_sha, rule_set_id,
                 version, snapshot_sha256, _now()),
            )

    def session(self, key: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT * FROM precheck_rule_authoring_sessions WHERE id=?", (key,)
            ).fetchone()
            if row is None:
                return None
            messages = conn.execute(
                "SELECT message_id, role, content, created_at "
                "FROM precheck_rule_authoring_messages WHERE session_id=? ORDER BY message_id",
                (key,),
            ).fetchall()
            revisions = conn.execute(
                "SELECT * FROM precheck_rule_authoring_revisions "
                "WHERE session_id=? ORDER BY revision",
                (key,),
            ).fetchall()
            publications = conn.execute(
                "SELECT * FROM precheck_rule_authoring_publications "
                "WHERE session_id=? ORDER BY rowid",
                (key,),
            ).fetchall()
        return {
            **dict(row),
            "messages": [dict(item) for item in messages],
            "revisions": [
                self._revision_view(dict(item)) for item in revisions
            ],
            "publications": [dict(item) for item in publications],
        }

    def sessions(self, limit: int = 30) -> list[dict]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT s.*, "
                "(SELECT MAX(revision) FROM precheck_rule_authoring_revisions r "
                " WHERE r.session_id=s.id) AS latest_revision, "
                "(SELECT MAX(version) FROM precheck_rule_authoring_publications p "
                " WHERE p.session_id=s.id) AS latest_version "
                "FROM precheck_rule_authoring_sessions s "
                "ORDER BY s.updated_at DESC, s.rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _revision_view(row: dict) -> dict:
        row["draft"] = json.loads(row["draft"]) if row["draft"] is not None else None
        row["contract"] = json.loads(row["contract"]) if row["contract"] is not None else None
        row["extraction"] = json.loads(row["extraction"]) if row["extraction"] is not None else None
        row["ok"] = bool(row["ok"])
        return row
