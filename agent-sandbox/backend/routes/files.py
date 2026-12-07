"""The /files surface: list, download (Range capable), inline preview, delete."""

from __future__ import annotations

import asyncio
import mimetypes
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response

from ..auth import require_auth
from ..db import get_conn
from pathlib import Path

from ..files_util import (
    chat_disk_usage,
    invalidate_usage,
    content_disposition,
    file_public,
    previewable,
    resolve_file_path,
    sync_workspace_files,
)
from ..jobs.paths import chat_root, workspace_dir

router = APIRouter(dependencies=[Depends(require_auth)])
PREVIEW_TEXT_LIMIT = 400_000


def _read_head(path: Path, limit: int) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(limit)
SORTS = {"date": "created_at DESC", "size": "size DESC", "name": "name COLLATE NOCASE ASC"}


@router.get("/api/files")
async def list_files(scope: str = "all", q: str = "", sort: str = "date",
                     cursor: int = 0, limit: int = 100, sync: bool = False):
    """List files. `sync` re-scans workspaces for agent-made files; the UI only
    asks when something actually changed, so this stays cheap per request."""
    conn = get_conn()
    chat_ids = [r["id"] for r in conn.execute("SELECT id FROM chats")]
    if sync:
        for cid in chat_ids:
            sync_workspace_files(cid)

    where = ["1=1"]
    params: list = []
    if scope == "presented":
        where.append("kind='presented'")
    elif scope == "uploaded":
        where.append("kind='uploaded'")
    elif scope == "workspace":
        # everything physically sitting in a workspace (uploads + agent output)
        where.append("kind IN ('uploaded','workspace')")
    else:
        # "all": one row per *logical* file. A published deliverable exists twice
        # (its workspace/uploaded original and the presented copy, at different
        # paths), so de-duplicate on (chat, rel_path) and keep the published row.
        where.append(
            "id IN (SELECT f2.id FROM files f2 WHERE NOT EXISTS ("
            "  SELECT 1 FROM files f3 WHERE f3.chat_id=f2.chat_id"
            "  AND COALESCE(f3.rel_path,'') = COALESCE(f2.rel_path,'')"
            "  AND (CASE f3.kind WHEN 'presented' THEN 0 WHEN 'workspace' THEN 1 ELSE 2 END)"
            "    < (CASE f2.kind WHEN 'presented' THEN 0 WHEN 'workspace' THEN 1 ELSE 2 END)))"
        )
    if q.strip():
        where.append("name LIKE ?")
        params.append(f"%{q.strip()}%")
    sql = f"SELECT * FROM files WHERE {' AND '.join(where)} ORDER BY {SORTS.get(sort, SORTS['date'])}"
    rows = conn.execute(sql, params).fetchall()
    total = len(rows)
    page = rows[cursor : cursor + limit]
    items = []
    for r in page:
        f = dict(r)
        pub = file_public(f)
        chat = conn.execute("SELECT title FROM chats WHERE id=?", (f["chat_id"],)).fetchone()
        pub["chat_title"] = chat["title"] if chat else "(deleted chat)"
        pub["missing"] = not os.path.exists(f["stored_path"])
        items.append(pub)
    used = sum(chat_disk_usage(cid) for cid in chat_ids)
    return {
        "items": items,
        "total": total,
        "next_cursor": cursor + limit if cursor + limit < total else None,
        "disk_used": used,
        "scope": scope,
        "sort": sort,
    }


@router.get("/api/files/{file_id}/download")
async def download(file_id: str):
    row = get_conn().execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such file")
    path = resolve_file_path(dict(row))
    if not path:
        raise HTTPException(404, "file is gone from disk")
    return FileResponse(
        path,
        media_type=row["mime"] or "application/octet-stream",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": content_disposition("attachment", row["name"]),
        },
    )


@router.get("/api/files/{file_id}/preview")
async def preview(file_id: str):
    row = get_conn().execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such file")
    f = dict(row)
    path = resolve_file_path(f)
    if not path:
        raise HTTPException(404, "file is gone from disk")
    name = f["name"].lower()
    if not previewable(f["name"]):
        raise HTTPException(415, "preview not supported for this type")

    if name.endswith(".md") or name.endswith(".markdown") or name.endswith(".txt") \
            or name.endswith(".log") or name.endswith(".csv") or name.endswith(".json"):
        # N12: read a bounded prefix, never the whole file -- a 150 MB log in a
        # 512 MB container used to cost +300 MB of RSS for one preview request
        text = await asyncio.to_thread(_read_head, path, PREVIEW_TEXT_LIMIT)
        return Response(
            text,
            media_type="text/plain; charset=utf-8",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": content_disposition("inline", f["name"]),
                "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
            },
        )

    mime = f["mime"] or mimetypes.guess_type(name)[0] or "application/octet-stream"
    if mime.startswith("text/") and "charset" not in mime:
        mime += "; charset=utf-8"
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
        "Content-Disposition": content_disposition("inline", f["name"]),
        "Cache-Control": "private, max-age=60",
    }
    if name.endswith(".svg"):
        # never render SVG as a document; force image context (bounded, too)
        head = await asyncio.to_thread(_read_head, path, PREVIEW_TEXT_LIMIT)
        return Response(head, media_type="image/svg+xml", headers=headers)
    # audio/video/pdf/image go through FileResponse: streamed, range-capable
    return FileResponse(path, media_type=mime, headers=headers)


@router.delete("/api/files/{file_id}")
async def delete_file(file_id: str, delete_from_workspace: bool = False):
    """Delete a file row (and the bytes it points at).

    Default is the *safe* one: removing a presented deliverable deletes the copy
    in `present/` and leaves the user's own workspace file alone. Deleting the
    workspace copy as well is opt-in via `?delete_from_workspace=true` -- the UI
    asks explicitly, because that file is usually the user's upload.
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such file")
    f = dict(row)
    root = chat_root(f["chat_id"]).resolve()

    def inside(p: Path) -> bool:
        try:
            p.resolve().relative_to(root)
            return True
        except Exception:  # noqa: BLE001
            return False

    own = Path(f["stored_path"])
    removed: list[str] = []
    if inside(own) and own.exists():
        # a presented row owns the copy in present/; a workspace/uploaded row
        # owns its file in the workspace
        if f["kind"] == "presented" or delete_from_workspace:
            try:
                own.unlink()
                removed.append(own.name)
            except OSError:
                pass
    twin = workspace_dir(f["chat_id"]) / f["rel_path"] if f.get("rel_path") else None
    if delete_from_workspace and f["kind"] == "presented" and twin and inside(twin) \
            and twin.exists() and twin.resolve() != own.resolve():
        try:
            twin.unlink()
            removed.append(twin.name)
        except OSError:
            pass

    # keep the rows consistent: drop the deleted row, and any sibling row that
    # now points at a file that no longer exists (the ghost row we used to leave)
    conn.execute("DELETE FROM files WHERE id=?", (file_id,))
    for other in conn.execute(
        "SELECT id, chat_id, stored_path FROM files WHERE chat_id=?", (f["chat_id"],)
    ).fetchall():
        if not Path(other["stored_path"]).exists():
            conn.execute("DELETE FROM files WHERE id=?", (other["id"],))
    invalidate_usage(f["chat_id"])
    return {"ok": True, "removed": bool(removed), "removed_files": removed, "name": f["name"]}
