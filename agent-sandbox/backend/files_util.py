"""File indexing helpers (DB rows for uploads, presented files, workspace scan)."""

from __future__ import annotations

import mimetypes
import os
import time
from pathlib import Path

from .db import get_conn, new_id
from .jobs.paths import (
    chat_root,
    present_dir,
    rel_to_workspace,
    safe_name,
    create_exclusive,
    workspace_dir,
)

def content_disposition(kind: str, name: str) -> str:
    """RFC 6266-safe header: quoted fallback + RFC 5987 UTF-8 form."""
    from urllib.parse import quote

    ascii_name = name.encode("ascii", "ignore").decode() or "file"
    ascii_name = ascii_name.replace('"', "").replace("\\", "_")
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


PREVIEWABLE = {".md", ".markdown", ".pdf", ".txt", ".log", ".csv", ".json",
               ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".mp4", ".webm", ".mp3", ".wav"}

EXTRA_MIME = {
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".7z": "application/x-7z-compressed",
}


def guess_mime(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    if ext in EXTRA_MIME:
        return EXTRA_MIME[ext]
    mime, _ = mimetypes.guess_type(name)
    return mime or "application/octet-stream"


def kind_label(name: str) -> str:
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    return (ext or "file").upper()


def previewable(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in PREVIEWABLE


def register_file(chat_id: str, kind: str, path: Path, name: str | None = None,
                  rel_path: str | None = None, must_exist: bool = True) -> dict:
    """Record a file row. `must_exist=False` tolerates a file that was removed
    straight after it was written (bookkeeping must not fail the tool call)."""
    name = name or path.name
    rel = rel_path if rel_path is not None else rel_to_workspace(chat_id, path)
    try:
        stored = str(path.resolve())
        size = path.stat().st_size if path.exists() else 0
    except OSError:
        if must_exist:
            raise
        stored, size = str(path), 0
    mime = guess_mime(name)
    conn = get_conn()
    existing = conn.execute(
        "SELECT id FROM files WHERE chat_id=? AND kind=? AND stored_path=?", (chat_id, kind, stored)
    ).fetchone()
    # (presented paths are unique per call, so a re-publish adds a row)
    if existing:
        conn.execute(
            "UPDATE files SET name=?, size=?, mime=?, created_at=? WHERE id=?",
            (name, size, mime, time.time(), existing["id"]),
        )
        fid = existing["id"]
    else:
        fid = new_id("file")
        conn.execute(
            """INSERT INTO files(id, chat_id, kind, name, rel_path, stored_path, size, mime, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (fid, chat_id, kind, name, rel, stored, size, mime, time.time()),
        )
    invalidate_usage(chat_id)
    return get_file(fid)  # type: ignore[return-value]


def get_file(file_id: str) -> dict | None:
    row = get_conn().execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    return dict(row) if row else None


def file_public(f: dict) -> dict:
    return {
        "id": f["id"],
        "chat_id": f["chat_id"],
        "kind": f["kind"],
        "name": f["name"],
        "size": f["size"],
        "mime": f["mime"],
        "created_at": f["created_at"],
        "ext": kind_label(f["name"]),
        "previewable": previewable(f["name"]),
    }


def resolve_file_path(f: dict) -> Path | None:
    """Only ever serve registered paths that live under the chat root."""
    root = chat_root(f["chat_id"]).resolve()
    try:
        p = Path(f["stored_path"]).resolve()
        p.relative_to(root)
    except Exception:  # noqa: BLE001
        return None
    return p if p.is_file() else None


def sync_workspace_files(chat_id: str) -> int:
    """Index files the agent created in the workspace (shown on /files).

    Uploads are already indexed when they land, and presented files are
    copies of workspace files, so neither is re-indexed here.
    """
    ws = workspace_dir(chat_id)
    if not ws.exists():
        return 0
    n = 0
    for path in ws.rglob("*"):
        if not path.is_file() or ".tmp" in path.parts:
            continue
        rel = str(path.relative_to(ws))
        row = get_conn().execute(
            "SELECT id FROM files WHERE chat_id=? AND rel_path=? "
            "AND kind IN ('workspace','uploaded','presented')",
            (chat_id, rel),
        ).fetchone()
        if not row:
            register_file(chat_id, "workspace", path, name=path.name, rel_path=rel)
            n += 1
        else:
            # N15: created_at is the file's identity for sorting and for
            # per-turn attribution -- a re-sync must never move it
            size = path.stat().st_size
            get_conn().execute(
                "UPDATE files SET size=? WHERE id=? AND size<>?", (size, row["id"], size)
            )
    return n


_usage_cache: dict[str, tuple[int, float, float]] = {}
USAGE_TTL = 5.0  # seconds


def invalidate_usage(chat_id: str) -> None:
    _usage_cache.pop(chat_id, None)


def _tree_stamp(root: Path) -> tuple[int, float]:
    """Cheap, change-sensitive fingerprint of a chat tree.

    The previous cache keyed on the chat *root's* mtime, which never changes
    when a file deep in `workspace/` does -- the number was stale forever. File
    rows miss raw writes (the agent can create files with exec_shell), so this
    walks the tree instead: a few hundred stat() calls, no reads.
    """
    newest = 0.0
    total = 0
    for dirpath, _dirs, names in os.walk(root):
        try:
            st = os.stat(dirpath)
            newest = max(newest, st.st_mtime)
        except OSError:
            pass
        for nm in names:
            try:
                st = os.stat(os.path.join(dirpath, nm))
            except OSError:
                continue
            total += st.st_size
            newest = max(newest, st.st_mtime)
    return total, newest


def chat_disk_usage(chat_id: str) -> int:
    """Bytes under a chat root, cached until the tree actually changes."""
    root = chat_root(chat_id)
    if not root.exists():
        return 0
    total, newest = _tree_stamp(root)
    hit = _usage_cache.get(chat_id)
    if hit and hit[0] == total and hit[1] == newest:
        return hit[0]
    _usage_cache[chat_id] = (total, newest, time.time())
    return total


def disk_usage(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, _dirs, names in os.walk(path):
        for nm in names:
            try:
                total += os.path.getsize(os.path.join(root, nm))
            except OSError:
                pass
    return total


def claim_present_path(chat_id: str, name: str) -> Path:
    """Reserve a fresh path in present/ (atomically, O_CREAT|O_EXCL)."""
    d = present_dir(chat_id)
    d.mkdir(parents=True, exist_ok=True)
    _, dest = create_exclusive(d, safe_name(name))
    return dest
