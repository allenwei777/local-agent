"""SQLite connection and schema initialization.

Business records live here; vector embeddings live in LanceDB. The schema
already carries owner/tenant columns reserved for future ACL/multi-tenant
support, even though the local build treats everything as public.
"""

from __future__ import annotations

import sqlite3

from app.config import Settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_path TEXT,
    owner_id TEXT,
    tenant_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    heading TEXT,
    text TEXT NOT NULL,
    \"order\" INTEGER NOT NULL,
    FOREIGN KEY (document_id) REFERENCES documents(document_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    title TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS images (
    image_id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
);
"""


def get_connection(settings: Settings) -> sqlite3.Connection:
    settings.ensure_dirs()
    conn = sqlite3.connect(settings.db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
    for name, declaration in {
        "status": "TEXT NOT NULL DEFAULT 'complete'",
        "model": "TEXT",
        "error": "TEXT",
    }.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE messages ADD COLUMN {name} {declaration}")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
    if "document_ids" not in columns:
        conn.execute(
            "ALTER TABLE conversations ADD COLUMN document_ids TEXT NOT NULL DEFAULT '[]'"
        )
    if "online_target" not in columns:
        conn.execute("ALTER TABLE conversations ADD COLUMN online_target TEXT")
    for table, additions in {
        "documents": {
            "status": "TEXT NOT NULL DEFAULT 'pending'",
            "error": "TEXT",
            "content_hash": "TEXT",
            "byte_size": "INTEGER DEFAULT 0",
            "indexed_chunks": "INTEGER DEFAULT 0",
            "version": "INTEGER DEFAULT 1",
            "char_count": "INTEGER DEFAULT 0",
            "segment_count": "INTEGER DEFAULT 0",
            "source_names": "TEXT NOT NULL DEFAULT '[]'",
        },
        "chunks": {
            "start_line": "INTEGER DEFAULT 1",
            "end_line": "INTEGER DEFAULT 1",
            "segment_id": "TEXT",
        },
        "messages": {
            "citations": "TEXT NOT NULL DEFAULT '[]'",
            "thinking": "TEXT NOT NULL DEFAULT ''",
            "prompt_tokens": "INTEGER",
            "completion_tokens": "INTEGER",
            "image_ids": "TEXT NOT NULL DEFAULT '[]'",
        },
    }.items():
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, declaration in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")
    conn.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(chunk_id UNINDEXED, terms)"
    )
    conn.execute(
        'CREATE INDEX IF NOT EXISTS chunks_document_order ON chunks(document_id, "order")'
    )
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS segments (
      segment_id TEXT PRIMARY KEY,
      document_id TEXT NOT NULL,
      ordinal INTEGER NOT NULL,
      title TEXT,
      start_line INTEGER NOT NULL,
      end_line INTEGER NOT NULL,
      char_count INTEGER NOT NULL,
      chunk_start_order INTEGER,
      chunk_end_order INTEGER,
      created_at TEXT NOT NULL,
      UNIQUE(document_id, ordinal)
    );
    CREATE INDEX IF NOT EXISTS segments_document ON segments(document_id, ordinal);
    """)
    conn.execute("UPDATE documents SET status = 'pending' WHERE status = 'indexing'")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, conversation_id TEXT,
      message_id INTEGER, status TEXT, model TEXT, created_at TEXT, updated_at TEXT);
    CREATE TABLE IF NOT EXISTS run_events (run_id TEXT, seq INTEGER, kind TEXT, data TEXT,
      created_at TEXT, PRIMARY KEY(run_id,seq));
    """)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
    if "run_id" not in columns:
        conn.execute("ALTER TABLE messages ADD COLUMN run_id TEXT")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
      job_id TEXT PRIMARY KEY, instruction TEXT NOT NULL, model TEXT NOT NULL,
      allow_diagnostics INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
      summary TEXT, result TEXT NOT NULL DEFAULT '', error TEXT,
      run_id TEXT, conversation_id TEXT, parent_job_id TEXT,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL, started_at TEXT, finished_at TEXT);
    CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs(status,created_at);
    """)
    conn.execute(
        "UPDATE jobs SET status='interrupted', error='Backend stopped during execution; retry explicitly', finished_at=CURRENT_TIMESTAMP WHERE status IN ('running','cancelling')"
    )
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS terminal_tasks (
      task_id TEXT PRIMARY KEY, instruction TEXT NOT NULL, model TEXT NOT NULL,
      relative_dir TEXT NOT NULL, status TEXT NOT NULL, plan TEXT, plan_hash TEXT,
      expires_at TEXT, confirmed_at TEXT, summary TEXT NOT NULL DEFAULT '', error TEXT,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL, started_at TEXT, finished_at TEXT);
    CREATE INDEX IF NOT EXISTS terminal_status_created ON terminal_tasks(status,created_at);
    CREATE TABLE IF NOT EXISTS terminal_steps (
      task_id TEXT NOT NULL, step_index INTEGER NOT NULL, status TEXT NOT NULL,
      stdout TEXT NOT NULL DEFAULT '', stderr TEXT NOT NULL DEFAULT '', exit_code INTEGER,
      error TEXT, started_at TEXT, finished_at TEXT, PRIMARY KEY(task_id,step_index));
    """)
    conn.execute(
        "UPDATE terminal_tasks SET status='interrupted',error='Service stopped; replan and confirm again' WHERE status IN ('planning','running','cancelling')"
    )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(terminal_tasks)")}
    if "outcome" not in columns:
        conn.execute("ALTER TABLE terminal_tasks ADD COLUMN outcome TEXT")
    if "approval" not in columns:
        conn.execute("ALTER TABLE terminal_tasks ADD COLUMN approval TEXT")
    if "digest" not in columns:
        conn.execute("ALTER TABLE terminal_tasks ADD COLUMN digest TEXT")
    if "conversation_id" not in columns:
        conn.execute("ALTER TABLE terminal_tasks ADD COLUMN conversation_id TEXT")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS terminal_conversations ("
        "conversation_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS terminal_conversation_created "
        "ON terminal_tasks(conversation_id,created_at)"
    )
    orphan = conn.execute(
        "SELECT 1 FROM terminal_tasks WHERE conversation_id IS NULL LIMIT 1"
    ).fetchone()
    if orphan:
        row = conn.execute(
            "SELECT conversation_id FROM terminal_conversations ORDER BY created_at, rowid LIMIT 1"
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE terminal_tasks SET conversation_id=? WHERE conversation_id IS NULL",
                (row[0],),
            )
        else:
            import uuid

            legacy = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO terminal_conversations (conversation_id,title,created_at) VALUES (?,?,CURRENT_TIMESTAMP)",
                (legacy, "历史"),
            )
            conn.execute(
                "UPDATE terminal_tasks SET conversation_id=? WHERE conversation_id IS NULL",
                (legacy,),
            )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(terminal_steps)")}
    if "facts" not in columns:
        conn.execute("ALTER TABLE terminal_steps ADD COLUMN facts TEXT")
    conn.execute("UPDATE terminal_steps SET status='interrupted' WHERE status='running'")
    conn.execute("UPDATE runs SET status='interrupted' WHERE status='running'")
    conn.execute("UPDATE messages SET status = 'interrupted' WHERE status = 'generating'")
    conn.commit()
    return conn
