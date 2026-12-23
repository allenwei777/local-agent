"""SQLite persistence for Aim 3 frozen precheck rule-set versions."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.precheck_domains import DEFAULT_DOMAIN

SCHEMA = """
CREATE TABLE IF NOT EXISTS precheck_rule_sets (
  id TEXT NOT NULL,
  version TEXT NOT NULL,
  title TEXT NOT NULL,
  source TEXT NOT NULL,
  payload TEXT NOT NULL,
  snapshot_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS precheck_rule_set_active (
  id TEXT PRIMARY KEY,
  version TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (id, version) REFERENCES precheck_rule_sets(id, version)
);
CREATE TABLE IF NOT EXISTS precheck_rule_set_origins (
  rule_set_id TEXT NOT NULL,
  version TEXT NOT NULL,
  origin_type TEXT NOT NULL,
  session_id TEXT,
  revision INTEGER,
  draft_sha TEXT,
  model TEXT,
  created_at TEXT NOT NULL,
  PRIMARY KEY (rule_set_id, version),
  FOREIGN KEY (rule_set_id, version) REFERENCES precheck_rule_sets(id, version)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PrecheckRuleSetRepository:
    def __init__(self, path: Path):
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        conn.commit()
        return conn

    def exists(self, rule_set_id: str, version: str) -> bool:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM precheck_rule_sets WHERE id=? AND version=?",
                (rule_set_id, version),
            ).fetchone()
        return row is not None

    def create(self, rule_set: dict, snapshot_sha256: str, origin: dict | None = None) -> dict:
        created_at = _now()
        payload = json.dumps(rule_set, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_rule_sets VALUES (?,?,?,?,?,?,?)",
                (rule_set["id"], rule_set["version"], rule_set["title"],
                 rule_set["source"], payload, snapshot_sha256, created_at),
            )
            if origin is not None:
                conn.execute(
                    "INSERT INTO precheck_rule_set_origins VALUES (?,?,?,?,?,?,?,?)",
                    (rule_set["id"], rule_set["version"], origin.get("origin_type", "manual"),
                     origin.get("session_id"), origin.get("revision"), origin.get("draft_sha"),
                     origin.get("model"), created_at),
                )
            active = conn.execute(
                "SELECT version FROM precheck_rule_set_active WHERE id=?",
                (rule_set["id"],),
            ).fetchone()
            if active is None:
                conn.execute(
                    "INSERT INTO precheck_rule_set_active VALUES (?,?,?)",
                    (rule_set["id"], rule_set["version"], created_at),
                )
        return self.get(rule_set["id"], rule_set["version"])

    def activate(self, rule_set_id: str, version: str) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO precheck_rule_set_active VALUES (?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET version=excluded.version, updated_at=excluded.updated_at",
                (rule_set_id, version, _now()),
            )

    def get(self, rule_set_id: str, version: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT s.*, a.version AS active_version "
                "FROM precheck_rule_sets s LEFT JOIN precheck_rule_set_active a ON a.id=s.id "
                "WHERE s.id=? AND s.version=?",
                (rule_set_id, version),
            ).fetchone()
        if row is None:
            return None
        rule_set = json.loads(row["payload"])
        return {
            "rule_set_id": row["id"],
            "version": row["version"],
            "domain": rule_set.get("domain", DEFAULT_DOMAIN),
            "title": row["title"],
            "source": row["source"],
            "rule_set": rule_set,
            "snapshot_sha256": row["snapshot_sha256"],
            "created_at": row["created_at"],
            "active": row["active_version"] == row["version"],
        }

    def list_versions(self, rule_set_id: str | None = None) -> list[dict]:
        with closing(self.connect()) as conn:
            sql = (
                "SELECT s.id, s.version, s.title, s.payload, s.snapshot_sha256, s.created_at, "
                "a.version AS active_version FROM precheck_rule_sets s "
                "LEFT JOIN precheck_rule_set_active a ON a.id=s.id "
            )
            params: tuple = ()
            if rule_set_id is not None:
                sql += "WHERE s.id=? "
                params = (rule_set_id,)
            sql += "ORDER BY s.id, s.rowid"
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            payload = json.loads(row["payload"])
            result.append({
                "rule_set_id": row["id"],
                "version": row["version"],
                "domain": payload.get("domain", DEFAULT_DOMAIN),
                "title": row["title"],
                "snapshot_sha256": row["snapshot_sha256"],
                "created_at": row["created_at"],
                "active": row["active_version"] == row["version"],
            })
        return result

    def active_version(self, rule_set_id: str) -> str | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT version FROM precheck_rule_set_active WHERE id=?",
                (rule_set_id,),
            ).fetchone()
        return row["version"] if row else None
