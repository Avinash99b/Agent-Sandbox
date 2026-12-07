"""SQLite storage: schema, migrations, FTS5, and small query helpers.

One connection per thread (WAL), created lazily. All writes go through
short-lived transactions; the DB stays tiny so this is cheap.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from .config import settings

_local = threading.local()
_init_lock = threading.Lock()
_initialised = False

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS chats (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL DEFAULT 'New chat',
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id          TEXT PRIMARY KEY,
    chat_id     TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role        TEXT NOT NULL,              -- user | assistant | tool
    content     TEXT NOT NULL DEFAULT '',
    -- JSON: attachments [{file_id,name}], tool_calls [{id,name,args,status,job_id,summary}]
    meta        TEXT NOT NULL DEFAULT '{}',
    seq         INTEGER NOT NULL,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, seq);

CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    chat_id     TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    message_id  TEXT,
    tool        TEXT NOT NULL,
    args        TEXT NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'queued',
    exit_code   INTEGER,
    error       TEXT,
    created_at  REAL NOT NULL,
    started_at  REAL,
    finished_at REAL,
    dir         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_chat ON jobs(chat_id, created_at);

CREATE TABLE IF NOT EXISTS files (
    id          TEXT PRIMARY KEY,
    chat_id     TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,              -- uploaded | presented | workspace
    name        TEXT NOT NULL,
    rel_path    TEXT NOT NULL DEFAULT '',   -- path inside workspace (workspace/uploaded)
    stored_path TEXT NOT NULL,              -- absolute path on the host
    size        INTEGER NOT NULL DEFAULT 0,
    mime        TEXT NOT NULL DEFAULT 'application/octet-stream',
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_files_chat ON files(chat_id, created_at);

CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
    kind, ref_id UNINDEXED, chat_id UNINDEXED, body, tokenize='unicode61'
);
"""


def db_path() -> Path:
    return settings.data_dir / "app.db"


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        return conn
    conn = sqlite3.connect(db_path(), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _local.conn = conn
    return conn


def init_db() -> None:
    global _initialised
    with _init_lock:
        if _initialised:
            return
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        (settings.data_dir / "chat").mkdir(exist_ok=True)
        conn = get_conn()
        conn.executescript(SCHEMA)
        # crash recovery: jobs left running belong to a dead process
        conn.execute(
            "UPDATE jobs SET status='lost', finished_at=? WHERE status IN ('running','queued')",
            (time.time(),),
        )
        _initialised = True


# --------------------------------------------------------------------------- ids

def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


# ------------------------------------------------------------------------- fts

def index_text(kind: str, ref_id: str, chat_id: str, body: str) -> None:
    conn = get_conn()
    conn.execute("DELETE FROM search WHERE kind=? AND ref_id=?", (kind, ref_id))
    if body.strip():
        conn.execute(
            "INSERT INTO search(kind, ref_id, chat_id, body) VALUES (?,?,?,?)",
            (kind, ref_id, chat_id, body[:20000]),
        )


def drop_index(kind: str, ref_id: str) -> None:
    get_conn().execute("DELETE FROM search WHERE kind=? AND ref_id=?", (kind, ref_id))


def search_chat_ids(q: str, limit: int = 50) -> list[str]:
    """FTS over message bodies + titles; returns chat ids ranked by best hit."""
    conn = get_conn()
    # quote each term so user input can never break FTS syntax
    terms = [f'"{t}"' for t in q.replace('"', " ").split() if t]
    if not terms:
        return []
    expr = " OR ".join(terms)
    try:
        rows = conn.execute(
            # MIN(rank) = the chat's *best* matching row; FTS5 rank is lower-is-better
            """SELECT chat_id, MIN(rank) AS r FROM (
                   SELECT chat_id, rank FROM search WHERE search MATCH ?
               ) GROUP BY chat_id ORDER BY r LIMIT ?""",
            (expr, limit),
        ).fetchall()
    except sqlite3.Error:
        rows = conn.execute(
            "SELECT DISTINCT chat_id FROM search WHERE body LIKE ? LIMIT ?",
            (f"%{q}%", limit),
        ).fetchall()
    ids = [r["chat_id"] for r in rows]
    # titles too (they live outside FTS for simplicity of updates)
    like = f"%{q}%"
    for r in conn.execute(
        "SELECT id FROM chats WHERE title LIKE ? ORDER BY updated_at DESC LIMIT ?", (like, limit)
    ):
        if r["id"] not in ids:
            ids.append(r["id"])
    return ids


def snippet(chat_id: str, q: str, width: int = 160) -> str:
    conn = get_conn()
    row = conn.execute(
        "SELECT body FROM search WHERE chat_id=? AND body LIKE ? LIMIT 1", (chat_id, f"%{q}%")
    ).fetchone()
    if not row:
        return ""
    body = row["body"]
    i = body.lower().find(q.lower())
    if i < 0:
        return body[:width]
    start = max(0, i - width // 3)
    out = body[start : start + width].replace("\n", " ")
    return ("…" if start else "") + out + ("…" if start + width < len(body) else "")


# --------------------------------------------------------------- json helpers

def dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def loads(raw: str | None, default: Any = None) -> Any:
    if not raw:
        return default if default is not None else {}
    try:
        return json.loads(raw)
    except Exception:
        return default if default is not None else {}


def rows(cur: Iterable[sqlite3.Row]) -> list[dict]:
    return [dict(r) for r in cur]
