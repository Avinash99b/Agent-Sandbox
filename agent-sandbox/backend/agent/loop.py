"""The agent loop: model -> tool calls -> jobs -> results -> model.

Streaming, cancellation, persistence and SSE events all live here. The model
client is pluggable so the app still works (with a scripted demo agent) when no
OPENAI_KEY is configured.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ..config import settings
from ..db import drop_index, dumps, get_conn, index_text, loads, new_id
from ..files_util import file_public, sync_workspace_files
from ..jobs.executors import result_for_model
from ..jobs.manager import bus, jobs
from ..jobs.paths import workspace_dir
from .demo import DemoClient
from .loop_types import StepResult
from .prompt import system_prompt, title_from
from .tools import TOOLS

log = logging.getLogger("sandbox.loop")

# A user can prefix a message with `/think` (or `/think:low|medium|high`) to
# request a higher reasoning budget for that turn. Default: no tag, nothing sent.
_THINK_RE = re.compile(r"^\s*/think(?::(?P<level>low|medium|high))?(?:\s+|$)", re.IGNORECASE)
_THINK_DEFAULT = "high"


def extract_thinking(text: str) -> tuple[str | None, str]:
    """Pull a leading `/think` tag out of `text`.

    Returns (level, remaining_text). `level` is None when there is no tag, so the
    request carries no reasoning hint at all.
    """
    m = _THINK_RE.match(text or "")
    if not m:
        return None, text
    level = (m.group("level") or _THINK_DEFAULT).lower()
    return level, (text or "")[m.end():]



# --------------------------------------------------------------- turn state

@dataclass
class TurnState:
    chat_id: str
    stream_id: str
    task: asyncio.Task | None = None
    cancelled: bool = False
    current_message: str | None = None
    thinking: str | None = None
    started_at: float = field(default_factory=time.time)


_turns: dict[str, TurnState] = {}
# Guards cancel->mutate->start per chat. Without it, /regenerate during a running
# turn started a second task (the first kept running, and Stop only reached the
# new one); sleeps in the routes were the only thing holding it together.
_chat_locks: dict[str, asyncio.Lock] = {}
_TERMINAL = {"killed", "killed_oom", "done", "failed"}


def chat_lock(chat_id: str) -> asyncio.Lock:
    lock = _chat_locks.get(chat_id)
    if lock is None:
        lock = asyncio.Lock()
        _chat_locks[chat_id] = lock
    return lock


async def _cancel_running(chat_id: str) -> None:
    """Cancel the active turn and wait for it to actually stop.

    Waiting is what makes the next start safe: the cancelled task may still be
    appending its final message, and the tool jobs it started would otherwise
    keep writing into the same chat.
    """
    t = _turns.get(chat_id)
    if not t or not t.task or t.task.done():
        return
    t.cancelled = True
    t.task.cancel()
    try:
        await asyncio.wait_for(asyncio.shield(t.task), timeout=10)
    except (asyncio.CancelledError, asyncio.TimeoutError, Exception):  # noqa: BLE001
        pass


def turn_state(chat_id: str) -> dict | None:
    t = _turns.get(chat_id)
    if not t:
        return None
    return {
        "chat_id": chat_id,
        "stream_id": t.stream_id,
        "running": t.task is not None and not t.task.done(),
        "message_id": t.current_message,
        # the UI uses this to attribute files to the right turn
        "started_at": t.started_at,
    }


def cancel_turn(chat_id: str) -> bool:
    t = _turns.get(chat_id)
    if not t or not t.task or t.task.done():
        return False
    t.cancelled = True
    t.task.cancel()
    return True


# -------------------------------------------------------------- model client

class RetryableError(Exception):
    """429/5xx/network: worth another attempt."""


class OpenAIClient:
    """Streaming chat-completions client that understands tool-call deltas.

    Transient failures are retried with exponential backoff; a retry only
    happens when nothing has been streamed yet, because the caller has already
    shown those tokens to the user.
    """

    RETRIES = 3

    def __init__(self) -> None:
        self.base = settings.openai_base
        self.key = settings.openai_key
        self.model = settings.model_name

    async def stream_step(self, messages: list[dict], on_delta,
                          already_emitted=None, reset=None, thinking=None) -> StepResult:
        last: Exception | None = None
        for attempt in range(self.RETRIES):
            try:
                return await self._stream_once(messages, on_delta, thinking)
            except RetryableError as exc:
                last = exc
                # If the browser has already seen tokens, a retry would append a
                # second copy. Either the caller can clear what it showed
                # (`reset`), or we stop and surface the failure.
                rewound = False
                if already_emitted and already_emitted():
                    if reset is None:
                        break
                    await reset()
                    rewound = True
                if attempt == self.RETRIES - 1:
                    break
                if rewound:
                    log.warning("model stream broke after output; retrying with a cleared message")
                delay = 1.5 * (2 ** attempt)
                log.warning("model call failed (%s); retrying in %.1fs", exc, delay)
                await asyncio.sleep(delay)
        raise RuntimeError(str(last) if last else "model call failed")

    async def _stream_once(self, messages: list[dict], on_delta,
                           thinking: str | None = None) -> StepResult:
        result = StepResult()
        payload = {
            "model": self.model,
            "messages": messages,
            "tools": TOOLS,
            "tool_choice": "auto",
            "temperature": 0.2,
            "stream": True,
        }
        # Only sent when the user asked for it (`/think`), so the default request
        # is byte-for-byte what it was before this option existed.
        if thinking:
            payload["reasoning_effort"] = thinking
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        partial: dict[int, dict] = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=20)) as client:
            async with client.stream(
                "POST", f"{self.base}/chat/completions", json=payload, headers=headers
            ) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "replace")[:500]
                    if resp.status_code in {408, 409, 425, 429} or resp.status_code >= 500:
                        raise RetryableError(f"{resp.status_code}: {body}")
                    raise RuntimeError(f"model endpoint {resp.status_code}: {body}")
                try:
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            chunk = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        choice = (chunk.get("choices") or [{}])[0]
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            result.content += delta["content"]
                            await on_delta(delta["content"])
                        for tc in delta.get("tool_calls") or []:
                            idx = tc.get("index", 0)
                            slot = partial.setdefault(
                                idx, {"id": "", "name": "", "arguments": ""}
                            )
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["arguments"] += fn["arguments"]
                        if choice.get("finish_reason"):
                            result.finish_reason = choice["finish_reason"]
                except (httpx.HTTPError, httpx.StreamError) as exc:
                    # nothing has been persisted yet; a retry is safe
                    raise RetryableError(f"stream broke: {exc}") from exc
        for idx in sorted(partial):
            slot = partial[idx]
            if not slot["name"]:
                continue
            args = slot["arguments"] or "{}"
            try:
                parsed = json.loads(args)
            except json.JSONDecodeError:
                parsed = {"_raw": args}
            result.tool_calls.append({
                "id": slot["id"] or new_id("call"),
                "name": slot["name"],
                "args": parsed,
            })
        return result


async def _stream_step(client, messages, on_delta, already_emitted, reset=None, thinking=None):
    """Call `stream_step`, tolerating demo/test doubles that take fewer kwargs."""
    try:
        return await client.stream_step(messages, on_delta,
                                        already_emitted=already_emitted, reset=reset,
                                        thinking=thinking)
    except TypeError as exc:
        if not any(k in str(exc) for k in
                   ("already_emitted", "thinking", "reset", "unexpected keyword")):
            raise
        try:
            return await client.stream_step(messages, on_delta,
                                            already_emitted=already_emitted, reset=reset)
        except TypeError:
            return await client.stream_step(messages, on_delta)


def make_client():
    return DemoClient() if settings.demo else OpenAIClient()


# ------------------------------------------------------------- persistence

def add_message(chat_id: str, role: str, content: str, meta: dict | None = None) -> dict:
    conn = get_conn()
    row = conn.execute("SELECT COALESCE(MAX(seq),0)+1 s FROM messages WHERE chat_id=?", (chat_id,)).fetchone()
    seq = int(row["s"])
    mid = new_id("msg")
    now = time.time()
    conn.execute(
        "INSERT INTO messages(id, chat_id, role, content, meta, seq, created_at) VALUES (?,?,?,?,?,?,?)",
        (mid, chat_id, role, content, dumps(meta or {}), seq, now),
    )
    conn.execute("UPDATE chats SET updated_at=? WHERE id=?", (now, chat_id))
    index_text("message", mid, chat_id, content)
    return {"id": mid, "chat_id": chat_id, "role": role, "content": content,
            "meta": meta or {}, "seq": seq, "created_at": now}


def update_message(message_id: str, content: str, meta: dict | None = None) -> None:
    conn = get_conn()
    if meta is None:
        conn.execute("UPDATE messages SET content=? WHERE id=?", (content, message_id))
    else:
        conn.execute("UPDATE messages SET content=?, meta=? WHERE id=?",
                     (content, dumps(meta), message_id))
    row = conn.execute("SELECT chat_id FROM messages WHERE id=?", (message_id,)).fetchone()
    if row:
        index_text("message", message_id, row["chat_id"], content)


HISTORY_MESSAGES = 120          # hard cap on rows sent to the model
HISTORY_TOOL_CHARS = 24_000     # budget for tool output inside the window


def history(chat_id: str, limit: int = HISTORY_MESSAGES) -> list[dict]:
    """A prompt window that always contains the current request.

    Rows are counted in *turns*, not in messages: a turn starts at a user
    message, so the window is cut at a turn boundary (it never starts with an
    orphaned `tool` row, and never drops the user message that opened the turn
    we are running). Tool output is budgeted separately, because many iterations
    of 16 KB stdout would blow any context window even at 60 rows.
    """
    conn = get_conn()
    rows = list(reversed(conn.execute(
        "SELECT * FROM messages WHERE chat_id=? ORDER BY seq DESC LIMIT ?", (chat_id, max(limit, 10))
    ).fetchall()))
    # cut at a user-message boundary (unless the very first row already is one)
    while rows and rows[0]["role"] != "user":
        rows.pop(0)
    # the newest user message must survive any trimming below
    last_user = next((i for i in range(len(rows) - 1, -1, -1)
                      if rows[i]["role"] == "user"), None)
    if last_user is None:
        return rows
    keep = rows[last_user:]
    # budget the tool output, oldest-first, keeping recent iterations intact
    used = 0
    trimmed: list[dict] = []
    for row in reversed(keep):
        if row["role"] == "tool":
            body = row["content"] or ""
            used += len(body)
            if used > HISTORY_TOOL_CHARS:
                row = {**dict(row), "content": json.dumps(
                    {"status": "elided", "note": "older tool output trimmed to fit the context window"}
                )}
        trimmed.append(row)
    return list(reversed(trimmed))


def build_model_messages(chat_id: str, files: list[str]) -> list[dict]:
    chat = get_conn().execute("SELECT title FROM chats WHERE id=?", (chat_id,)).fetchone()
    pending_call_ids: set[str] = set()
    msgs: list[dict] = [{
        "role": "system",
        "content": system_prompt(chat["title"] if chat else "", files),
    }]
    for r in history(chat_id):
        meta = loads(r["meta"], {})
        if r["role"] == "user":
            atts = meta.get("attachments") or []
            note = ""
            if atts:
                note = "\n\n[attached files: " + ", ".join(a["name"] for a in atts) + "]"
            msgs.append({"role": "user", "content": (r["content"] or "") + note})
        elif r["role"] == "assistant":
            calls = meta.get("tool_calls") or []
            entry: dict = {"role": "assistant", "content": r["content"] or ""}
            if calls:
                entry["tool_calls"] = [{
                    "id": c["id"], "type": "function",
                    "function": {"name": c["name"],
                                 "arguments": json.dumps(c.get("args") or {})},
                } for c in calls]
                pending_call_ids = {c["id"] for c in calls}
            msgs.append(entry)
        elif r["role"] == "tool":
            call_id = meta.get("tool_call_id", "")
            if not call_id or call_id not in pending_call_ids:
                continue  # orphaned result: the model never sees it
            pending_call_ids.discard(call_id)
            msgs.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": r["content"] or "{}",
            })
    # N3: an interrupted turn leaves assistant tool_calls with no replies, which
    # OpenAI-compatible endpoints reject for the rest of the chat's life. Every
    # unanswered call gets a synthetic "interrupted" result so the history stays
    # valid.
    if pending_call_ids:
        fixed: list[dict] = []
        for entry in msgs:
            fixed.append(entry)
            for call in entry.get("tool_calls") or []:
                if call["id"] in pending_call_ids:
                    fixed.append({
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps({"status": "interrupted",
                                               "note": "the turn was stopped before this tool finished"}),
                    })
        msgs = fixed
    return msgs


def workspace_listing(chat_id: str, cap: int = 80) -> list[str]:
    """Up to `cap` workspace files, without sorting the entire tree.

    `sorted(rglob("*"))` walked and sorted every entry before the cap applied,
    which is the wrong order of work on a 0.2 vCPU box -- so a chat with 50k
    files paid for all of them twice per iteration.
    """
    ws = workspace_dir(chat_id)
    out: list[str] = []
    if not ws.exists():
        return out
    try:
        for dirpath, _dirs, names in os.walk(ws):
            for nm in names:
                if ".tmp" in nm:
                    continue
                try:
                    out.append(str((Path(dirpath) / nm).relative_to(ws)))
                except ValueError:
                    continue
                if len(out) >= cap:
                    out.sort()
                    return out
    except OSError:
        pass
    out.sort()
    return out


# ------------------------------------------------------------------- events

async def emit(chat_id: str, event: str, data: dict) -> None:
    await bus.publish(chat_id, event, data)


# --------------------------------------------------------------- tool phase

ARG_ECHO_LIMIT = 4000


def public_args(name: str, args: dict) -> dict:
    """`args` as the UI needs them: big payloads are summarised, not repeated.

    N16: a 48 MB `write_file` used to be copied into the SSE ring, the message
    meta and every replay buffer. The job keeps the real args; everything that
    goes over the wire gets a summary instead.
    """
    try:
        blob = json.dumps(args)
    except (TypeError, ValueError):
        return {"_unserialisable": True}
    if len(blob) <= ARG_ECHO_LIMIT:
        return args
    return {"_omitted": True, "bytes": len(blob), "summary": jobs.summary(name, args)}


async def run_tool_calls(chat_id: str, message_id: str, calls: list[dict]) -> list[dict]:
    """Create a job per tool call, wait the grace window, return results."""
    started: list[dict] = []
    for call in calls:
        job = jobs.submit(chat_id, call["name"], call.get("args") or {}, message_id)
        call["job_id"] = job["id"]
        started.append({"call": call, "job": job})
        await emit(chat_id, "tool_call", {
            "message_id": message_id,
            "tool_call_id": call["id"],
            "name": call["name"],
            "args": public_args(call["name"], call.get("args") or {}),
            "job_id": job["id"],
            "status": "running",
            "summary": jobs.summary(call["name"], call.get("args") or {}),
        })

    await asyncio.gather(*[
        jobs.wait(s["job"]["id"], settings.job_grace_seconds) for s in started
    ])

    out: list[dict] = []
    for s in started:
        call, job = s["call"], s["job"]
        result = result_for_model(job["id"])
        cur = jobs.get(job["id"]) or job
        payload = {k: result.get(k) for k in ("status", "exit_code", "error", "stdout_tail",
                                              "stderr_tail", "hint") if result.get(k) is not None}
        update_meta = {
            "message_id": message_id,
            "tool_call_id": call["id"],
            "name": call["name"],
            "args": public_args(call["name"], call.get("args") or {}),
            "job_id": job["id"],
            "status": cur["status"],
            "summary": jobs.summary(call["name"], call.get("args") or {}),
            "result": payload,
            "display": loads("{}"),
        }
        add_message(chat_id, "tool", json.dumps(result)[:200000], update_meta)
        await emit(chat_id, "tool_result", update_meta)
        out.append({"call": call, "result": result})
    return out


# ----------------------------------------------------------------- the loop

async def _listing(chat_id: str) -> list[str]:
    """Off-loop workspace listing; a stub in tests may be plain sync."""
    try:
        res = workspace_listing(chat_id)
        if inspect.isawaitable(res):
            return await res
        return res
    except Exception:  # noqa: BLE001 - a listing failure must not kill the turn
        log.exception("workspace listing failed")
        return []


async def run_turn(state: TurnState, user_text: str, attachments: list[dict]) -> None:
    chat_id = state.chat_id
    client = make_client()
    try:
        # N13: the tree walk is O(files); keep it off the event loop
        files = await _listing(chat_id)
        messages = build_model_messages(chat_id, files)
        for iteration in range(settings.max_tool_iterations):
            if state.cancelled:
                break
            await emit(chat_id, "status", {"state": "thinking", "iteration": iteration})
            msg = add_message(chat_id, "assistant", "", {"tool_calls": [], "streaming": True})
            state.current_message = msg["id"]
            await emit(chat_id, "message_start", {"id": msg["id"], "role": "assistant",
                                                  "created_at": msg["created_at"]})
            buffer: list[str] = []
            emitted: list[str] = []  # everything the browser has already seen
            last_flush = 0.0

            async def on_delta(text: str) -> None:
                nonlocal last_flush
                buffer.append(text)
                emitted.append(text)
                now = time.time()
                if now - last_flush > 0.06:
                    last_flush = now
                    await emit(chat_id, "delta", {"message_id": msg["id"], "text": "".join(buffer)})
                    buffer.clear()

            try:
                async def reset_stream() -> None:
                    """Throw away a partially streamed step (retry after output)."""
                    emitted.clear()
                    buffer.clear()
                    await emit(chat_id, "reset", {"message_id": msg["id"]})

                step = await _stream_step(client, messages, on_delta,
                                          lambda: bool(emitted), reset_stream,
                                          thinking=state.thinking)
            except asyncio.CancelledError:
                # N10: persist what the user actually watched, not the unflushed tail
                partial = "".join(emitted)
                if partial:
                    update_message(msg["id"], partial, {"tool_calls": [], "stopped": True})
                raise
            except Exception as exc:  # noqa: BLE001
                log.exception("model error")
                text = ("\n\n**The model endpoint failed.**\n\n```\n" + str(exc)[:1200] + "\n```\n\n"
                        "Check `OPENAI_BASE` / `OPENAI_KEY` / `MODEL_NAME`, then use Retry.")
                update_message(msg["id"], text, {"tool_calls": [], "error": str(exc)[:500]})
                await emit(chat_id, "delta", {"message_id": msg["id"], "text": text})
                await emit(chat_id, "done", {"message_id": msg["id"], "error": True})
                return

            if buffer:
                await emit(chat_id, "delta", {"message_id": msg["id"], "text": "".join(buffer)})

            calls = step.tool_calls
            if state.cancelled:
                update_message(msg["id"], step.content, {"tool_calls": [], "stopped": True})
                await emit(chat_id, "done", {"message_id": msg["id"], "stopped": True})
                return

            if not calls:
                update_message(msg["id"], step.content, {"tool_calls": [], "done": True})
                await emit(chat_id, "done", {"message_id": msg["id"]})
                await asyncio.to_thread(sync_workspace_files, chat_id)
                await emit(chat_id, "files_changed", {})
                return

            meta_calls = [{
                "id": c["id"], "name": c["name"],
                "args": public_args(c["name"], c.get("args") or {}),
                "status": "running", "summary": jobs.summary(c["name"], c.get("args") or {}),
            } for c in calls]
            update_message(msg["id"], step.content, {"tool_calls": meta_calls, "done": False})
            if step.content:
                await emit(chat_id, "message_final", {"message_id": msg["id"], "content": step.content,
                                                      "tool_calls": meta_calls})

            results = await run_tool_calls(chat_id, msg["id"], calls)
            # refresh per-call status in the assistant message meta
            for entry in meta_calls:
                call = next((r["call"] for r in results if r["call"]["id"] == entry["id"]), None)
                if call:
                    job = jobs.get(call.get("job_id") or "")
                    entry["job_id"] = call.get("job_id")
                    entry["status"] = (job or {}).get("status", "failed")
            update_message(msg["id"], step.content, {"tool_calls": meta_calls, "done": True})
            await emit(chat_id, "message_final", {"message_id": msg["id"], "content": step.content,
                                                  "tool_calls": meta_calls})
            messages = build_model_messages(chat_id, await _listing(chat_id))

        # iteration guard tripped
        msg = add_message(chat_id, "assistant",
                          "I stopped after the maximum number of tool steps. "
                          "Tell me how you'd like to continue.", {"tool_calls": [], "done": True})
        await emit(chat_id, "message_final", {"message_id": msg["id"],
                                             "content": msg["content"], "tool_calls": []})
        await emit(chat_id, "done", {"message_id": msg["id"]})
    except asyncio.CancelledError:
        await emit(chat_id, "done", {"stopped": True})
    except Exception as exc:  # noqa: BLE001
        log.exception("turn failed")
        await emit(chat_id, "error", {"message": str(exc)[:400]})
        await emit(chat_id, "done", {"error": True})
    finally:
        state.current_message = None
        await emit(chat_id, "status", {"state": "idle"})


# ------------------------------------------------------------------- public

def _turn_floor(chat_id: str) -> float:
    """Timestamp of the newest message, so the turn can be delimited in time.

    The UI attributes files to a turn by time, and messages share a second, so
    a turn needs its own floor rather than "after the previous assistant reply".
    """
    row = get_conn().execute(
        "SELECT MAX(created_at) AS t FROM messages WHERE chat_id=?", (chat_id,)
    ).fetchone()
    return float(row["t"] or 0.0)


async def start_turn(
    chat_id: str, text: str, attachment_ids: list[str], reindex_user_message: bool = True
) -> dict:
    async with chat_lock(chat_id):
        await _cancel_running(chat_id)
        return _start_turn_locked(chat_id, text, attachment_ids, reindex_user_message)


def _start_turn_locked(
    chat_id: str, text: str, attachment_ids: list[str], reindex_user_message: bool = True
) -> dict:
    """Persist the user message and kick off generation. Returns stream info."""
    conn = get_conn()
    atts = []
    for fid in attachment_ids:
        row = conn.execute("SELECT * FROM files WHERE id=? AND chat_id=?", (fid, chat_id)).fetchone()
        if row:
            atts.append(file_public(dict(row)))
    thinking, text = extract_thinking(text)
    meta: dict = {"attachments": atts}
    if thinking:
        meta["thinking"] = thinking
    user_msg = (
        add_message(chat_id, "user", text, meta)
        if reindex_user_message
        else {"id": "", "content": text, "meta": meta}
    )

    # auto title from the first user message
    chat = conn.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
    if chat and chat["title"] in {"New chat", ""}:
        title = title_from(text or (atts[0]["name"] if atts else ""))
        conn.execute("UPDATE chats SET title=? WHERE id=?", (title, chat_id))
        index_text("title", chat_id, chat_id, title)

    state = TurnState(chat_id=chat_id, stream_id=new_id("stream"))
    state.thinking = thinking
    state.started_at = _turn_floor(chat_id)
    _turns[chat_id] = state
    state.task = asyncio.create_task(
        run_turn(state, text, atts), name=f"turn:{chat_id}"
    )
    return {"stream_id": state.stream_id, "user_message": user_msg}


async def regenerate(chat_id: str) -> dict:
    """Drop the last assistant/tool block and re-run the last user message.

    Cancels any running turn first (inside the chat lock): previously a
    regenerate during a running turn left *two* turns alive, and Stop only
    reached the newest one.
    """
    async with chat_lock(chat_id):
        await _cancel_running(chat_id)
        await _kill_chat_jobs(chat_id)
        return _regenerate_locked(chat_id)


async def _kill_chat_jobs(chat_id: str) -> None:
    for job in jobs.list(chat_id, status="running"):
        jobs.kill(job["id"], force=True)


def _regenerate_locked(chat_id: str) -> dict:
    conn = get_conn()
    rows = history(chat_id, limit=200)
    last_user = None
    for r in reversed(rows):
        if r["role"] == "user":
            last_user = r
            break
    if last_user is None:
        raise ValueError("nothing to regenerate")
    doomed = conn.execute(
        "SELECT id FROM messages WHERE chat_id=? AND seq>? AND role IN ('assistant','tool')",
        (chat_id, last_user["seq"]),
    ).fetchall()
    conn.execute(
        "DELETE FROM messages WHERE chat_id=? AND seq>? AND role IN ('assistant','tool')",
        (chat_id, last_user["seq"]),
    )
    for row in doomed:  # keep search honest: no ghost hits for deleted replies
        drop_index("message", row["id"])
    meta = loads(last_user["meta"], {})
    atts = meta.get("attachments") or []
    thinking = meta.get("thinking")
    if thinking:
        content = last_user["content"]
    else:  # e.g. an edited message that carried the tag inline
        thinking, content = extract_thinking(last_user["content"])
    state = TurnState(chat_id=chat_id, stream_id=new_id("stream"))
    state.thinking = thinking
    state.started_at = _turn_floor(chat_id)
    _turns[chat_id] = state
    state.task = asyncio.create_task(
        run_turn(state, content, atts), name=f"turn:{chat_id}"
    )
    return {"stream_id": state.stream_id, "user_message_id": last_user["id"]}
