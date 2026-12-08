"""Chat CRUD, message history, uploads, streaming and turn control."""

from __future__ import annotations

import asyncio
import os
import json
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..agent.loop import (
    _cancel_running,
    cancel_turn,
    chat_lock,
    extract_thinking,
    regenerate,
    start_turn,
    turn_state,
)
from ..auth import require_auth
from ..config import settings
from ..db import drop_index, get_conn, loads, new_id, search_chat_ids, snippet
from ..files_util import file_public, register_file, sync_workspace_files
from ..jobs.manager import bus, jobs
from ..jobs.paths import (
    ensure_chat_dirs,
    remove_chat_dirs,
    safe_name,
    create_exclusive,
    workspace_dir,
)

router = APIRouter(dependencies=[Depends(require_auth)])
CHUNK = 1024 * 1024


# --------------------------------------------------------------------- chats

def _chat_public(row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("/api/chats")
async def list_chats(cursor: float | None = None, limit: int = 30, q: str = ""):
    limit = max(1, min(limit, 100))
    conn = get_conn()
    if q.strip():
        ids = search_chat_ids(q.strip())
        if not ids:
            return {"items": [], "next_cursor": None, "query": q, "matches": {}}
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT * FROM chats WHERE id IN ({marks}) ORDER BY updated_at DESC LIMIT ?",
            (*ids, limit),
        ).fetchall()
        items = [_chat_public(r) for r in rows]
        for it in items:
            it["snippet"] = snippet(it["id"], q.strip())
        return {"items": items, "next_cursor": None, "query": q}
    sql = "SELECT * FROM chats"
    params: list = []
    if cursor:
        sql += " WHERE updated_at < ?"
        params.append(cursor)
    sql += " ORDER BY updated_at DESC LIMIT ?"
    params.append(limit + 1)
    rows = conn.execute(sql, params).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [_chat_public(r) for r in rows],
        "next_cursor": rows[-1]["updated_at"] if more and rows else None,
        "query": q,
    }


@router.post("/api/chats")
async def create_chat():
    cid = new_id("chat")
    now = time.time()
    get_conn().execute(
        "INSERT INTO chats(id, title, created_at, updated_at) VALUES (?,?,?,?)",
        (cid, "New chat", now, now),
    )
    ensure_chat_dirs(cid)
    return {"id": cid, "title": "New chat", "created_at": now, "updated_at": now}


class RenameBody(BaseModel):
    title: str


@router.patch("/api/chats/{chat_id}")
async def rename_chat(chat_id: str, body: RenameBody):
    title = " ".join(body.title.split())[:120] or "Untitled"
    conn = get_conn()
    cur = conn.execute("UPDATE chats SET title=?, updated_at=? WHERE id=?",
                       (title, time.time(), chat_id))
    if cur.rowcount == 0:
        raise HTTPException(404, "no such chat")
    return {"ok": True, "title": title}


@router.delete("/api/chats/{chat_id}")
async def delete_chat(chat_id: str):
    conn = get_conn()
    if not conn.execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone():
        raise HTTPException(404, "no such chat")
    for job in jobs.list(chat_id, limit=200):
        jobs.kill(job["id"], force=True)
    if turn_state(chat_id):
        cancel_turn(chat_id)
    conn.execute("DELETE FROM search WHERE chat_id=?", (chat_id,))
    bus.forget(chat_id)
    conn.execute("DELETE FROM chats WHERE id=?", (chat_id,))
    remove_chat_dirs(chat_id)
    return {"ok": True}


@router.get("/api/chats/{chat_id}")
async def get_chat(chat_id: str):
    row = get_conn().execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such chat")
    data = _chat_public(row)
    data["turn"] = turn_state(chat_id)
    return data


# ------------------------------------------------------------------ messages

def _message_public(row) -> dict:
    meta = loads(row["meta"], {})
    calls = meta.get("tool_calls") or []
    for c in calls:
        job = jobs.get(c.get("job_id") or "") if c.get("job_id") else None
        if job:
            c["status"] = job["status"]
            c["exit_code"] = job.get("exit_code")
    return {
        "id": row["id"],
        "role": row["role"],
        "content": row["content"],
        "meta": {**meta, "tool_calls": calls},
        "seq": row["seq"],
        "created_at": row["created_at"],
    }


@router.get("/api/chats/{chat_id}/messages")
async def messages(chat_id: str):
    conn = get_conn()
    if not conn.execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone():
        raise HTTPException(404, "no such chat")
    rows = conn.execute(
        "SELECT * FROM messages WHERE chat_id=? ORDER BY seq", (chat_id,)
    ).fetchall()
    msgs = [_message_public(r) for r in rows]
    attachments = conn.execute(
        "SELECT * FROM files WHERE chat_id=? AND kind IN ('uploaded','presented') "
        "ORDER BY created_at", (chat_id,)
    ).fetchall()
    chat = conn.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
    return {
        "chat": _chat_public(chat) if chat else None,
        "messages": msgs,
        "files": [file_public(dict(r)) for r in attachments],
        "turn": turn_state(chat_id),
        "event_cursor": bus.current_id(chat_id),
    }


class SendBody(BaseModel):
    content: str = ""
    file_ids: list[str] = []


@router.post("/api/chats/{chat_id}/messages")
async def send_message(chat_id: str, body: SendBody):
    conn = get_conn()
    if not conn.execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone():
        raise HTTPException(404, "no such chat")
    if not body.content.strip() and not body.file_ids:
        raise HTTPException(400, "empty message")
    # start_turn serialises cancel->start under the per-chat lock; the route no
    # longer relies on a sleep to avoid two turns overlapping
    return await start_turn(chat_id, body.content, body.file_ids)


@router.post("/api/chats/{chat_id}/stop")
async def stop(chat_id: str):
    stopped = cancel_turn(chat_id)
    for job in jobs.list(chat_id, status="running"):
        jobs.kill(job["id"], force=True)
    return {"ok": True, "stopped": stopped}


class EditBody(BaseModel):
    content: str


@router.patch("/api/chats/{chat_id}/messages/{message_id}")
async def edit_message(chat_id: str, message_id: str, body: EditBody):
    """Edit a user turn: everything after it is discarded, then the turn re-runs.

    This is what "edit last message" must mean -- appending a second copy of the
    prompt would leave the model answering both.
    """
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM messages WHERE id=? AND chat_id=?", (message_id, chat_id)
    ).fetchone()
    if not row:
        raise HTTPException(404, "no such message")
    if row["role"] != "user":
        raise HTTPException(400, "only user messages can be edited")
    text = body.content.strip()
    if not text:
        raise HTTPException(400, "empty message")
    thinking, text = extract_thinking(text)

    meta = loads(row["meta"], {})
    meta.pop("thinking", None)
    if thinking:
        meta["thinking"] = thinking
    atts = [a["id"] for a in (meta.get("attachments") or []) if a.get("id")]

    # hold the chat lock across cancel -> truncate -> restart, so the discarded
    # turn cannot append a message behind our back (or leave jobs running)
    async with chat_lock(chat_id):
        await _cancel_running(chat_id)
        for job in jobs.list(chat_id, status="running"):
            jobs.kill(job["id"], force=True)

        doomed = conn.execute(
            "SELECT id FROM messages WHERE chat_id=? AND seq>?", (chat_id, row["seq"])
        ).fetchall()
        conn.execute("DELETE FROM messages WHERE chat_id=? AND seq>?", (chat_id, row["seq"]))
        for d in doomed:
            drop_index("message", d["id"])

        conn.execute("UPDATE messages SET content=?, meta=? WHERE id=?",
                     (text, json.dumps(meta), message_id))
        from ..db import index_text

        index_text("message", message_id, chat_id, text)

    info = await start_turn(chat_id, text, atts, reindex_user_message=False)
    return {"ok": True, **info}


@router.post("/api/chats/{chat_id}/regenerate")
async def regen(chat_id: str):
    try:
        return await regenerate(chat_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# -------------------------------------------------------------------- upload

@router.post("/api/chats/{chat_id}/upload")
async def upload(
    chat_id: str,
    file: UploadFile = File(...),
    replace_id: str | None = Form(None),
):
    conn = get_conn()
    if not conn.execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone():
        raise HTTPException(404, "no such chat")
    ensure_chat_dirs(chat_id)
    ws = workspace_dir(chat_id)
    name, dest = create_exclusive(ws, safe_name(file.filename or "upload"))
    written = 0
    try:
        with open(dest, "wb") as fh:  # the file was reserved with O_EXCL just above
            while True:
                chunk = await file.read(CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if settings.max_upload_mb and written > settings.max_upload_mb * 1024 * 1024:
                    raise HTTPException(413, f"file exceeds MAX_UPLOAD_MB={settings.max_upload_mb}")
                fh.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(507, f"write failed (disk full?): {exc}") from exc
    rec = register_file(chat_id, "uploaded", dest, name=name)
    get_conn().execute("UPDATE chats SET updated_at=? WHERE id=?", (time.time(), chat_id))
    return file_public(rec)


# -------------------------------------------------------------------- stream

@router.get("/api/chats/{chat_id}/stream")
async def stream(chat_id: str, request: Request, last_event_id: str | None = None):
    if not get_conn().execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone():
        raise HTTPException(404, "no such chat")
    # EventSource reconnects only update the header, so trust whichever cursor
    # is furthest along (the client may pass either).
    def _int(raw: str | None) -> int:
        try:
            return int(raw or 0)
        except ValueError:
            return 0

    since = max(_int(last_event_id), _int(request.headers.get("last-event-id")))
    # A cursor from a previous process is meaningless now (ids embed the boot
    # epoch): honouring it would either replay everything or, worse, make the
    # client discard the new epoch's events as "already seen".
    if since and bus.epoch_of(since) != bus.epoch:
        since = 0

    async def gen():
        q, replay = bus.subscribe(chat_id, since)
        try:
            yield ": connected\n\n"
            for seq, event, data in replay:
                yield _sse(seq, event, data)
            while True:
                if await request.is_disconnected():
                    break
                try:
                    seq, event, data = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield _sse(seq, event, data)
        finally:
            bus.unsubscribe(chat_id, q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


def _sse(seq: int, event: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"id: {seq}\nevent: {event}\ndata: {payload}\n\n"


# --------------------------------------------------------------------- jobs

@router.get("/api/chats/{chat_id}/jobs")
async def chat_jobs(chat_id: str, status: str | None = None, limit: int = 50):
    return {"items": jobs.list(chat_id, status, limit)}


@router.get("/api/jobs/{job_id}")
async def job_info(job_id: str, tail_lines: int = 200):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "no such job")
    out = jobs.public(job)
    logs = jobs.read_log(job_id, lines=max(1, min(tail_lines, 5000)))
    out["stdout"] = logs["stdout"]
    out["stderr"] = logs["stderr"]
    return out


class KillBody(BaseModel):
    forceKill: bool = False


@router.post("/api/jobs/{job_id}/kill")
async def kill_job(job_id: str, body: KillBody | None = None):
    res = jobs.kill(job_id, bool(body.forceKill) if body else False)
    if not res:
        raise HTTPException(404, "no such job")
    return jobs.public(res)


# --------------------------------------------------------------- workspace

@router.get("/api/chats/{chat_id}/workspace")
async def workspace_tree(chat_id: str):
    if not get_conn().execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone():
        raise HTTPException(404, "no such chat")
    # tree walks are O(files); keep them off the event loop (SSE must keep flowing)
    out = await asyncio.to_thread(_workspace_tree_sync, chat_id)
    return {"items": out, "total": sum(i["size"] for i in out)}


def _workspace_tree_sync(chat_id: str) -> list[dict]:
    sync_workspace_files(chat_id)  # cheap: only walks this one chat
    ws = workspace_dir(chat_id)
    out: list[dict] = []
    if not ws.exists():
        return out
    for dirpath, _dirs, names in os.walk(ws):
        for nm in names:
            if ".tmp" in nm:
                continue
            p = Path(dirpath) / nm
            try:
                st = p.stat()
                out.append({"path": str(p.relative_to(ws)), "size": st.st_size,
                            "mtime": st.st_mtime})
            except OSError:
                continue
    out.sort(key=lambda i: i["path"])
    return out
