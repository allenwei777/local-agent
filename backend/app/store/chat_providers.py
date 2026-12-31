"""Non-secret chat provider profiles in the local workbench database."""

import sqlite3
from uuid import uuid4


class RevisionConflict(Exception):
    pass


class ChatProviderRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_providers (
                provider_id TEXT PRIMARY KEY,
                revision INTEGER NOT NULL,
                profile TEXT NOT NULL,
                remembered INTEGER NOT NULL DEFAULT 0
            )
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(chat_providers)")}
        if "remembered" not in columns:
            conn.execute(
                "ALTER TABLE chat_providers ADD COLUMN remembered INTEGER NOT NULL DEFAULT 0"
            )
            conn.commit()

    def list_all(self):
        return self.conn.execute("SELECT * FROM chat_providers ORDER BY rowid").fetchall()

    def get(self, key: str) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM chat_providers WHERE provider_id=?", (key,)
        ).fetchone()
        if row is None:
            raise KeyError(key)
        return row

    def create(self, profile: str) -> str:
        key = uuid4().hex
        with self.conn:
            self.conn.execute(
                "INSERT INTO chat_providers (provider_id,revision,profile) VALUES (?, 1, ?)",
                (key, profile),
            )
        return key

    def replace(self, key: str, revision: int, profile: str, remembered: bool | None = None):
        with self.conn:
            result = self.conn.execute(
                "UPDATE chat_providers SET profile=?, revision=revision+1, "
                "remembered=COALESCE(?, remembered) "
                "WHERE provider_id=? AND revision=?",
                (profile, remembered, key, revision),
            )
            if result.rowcount != 1:
                raise RevisionConflict

    def set_remembered(self, key: str, remembered: bool):
        with self.conn:
            self.conn.execute(
                "UPDATE chat_providers SET remembered=? WHERE provider_id=?", (remembered, key)
            )

    def delete(self, key: str, revision: int):
        with self.conn:
            result = self.conn.execute(
                "DELETE FROM chat_providers WHERE provider_id=? AND revision=?", (key, revision)
            )
            if result.rowcount != 1:
                raise RevisionConflict
