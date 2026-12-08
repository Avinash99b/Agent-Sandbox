"""Job manager: queue, 60 s grace window, process-group kill, memory watchdog.

Every tool call is a job. A job is born `queued`, becomes `running` when a
concurrency slot frees up, and ends `done | failed | killed | killed_oom`.
While running it owns a directory with stdout.log, stderr.log and meta.json.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..config import settings
from ..db import dumps, get_conn, loads, new_id, rows

log = logging.getLogger("sandbox.jobs")

TERMINAL = {"done", "failed", "killed", "killed_oom", "lost"}

Executor = Callable[[dict], Awaitable[None]]


# The id must stay inside JavaScript's safe-integer range (2^53-1): the browser
# parses Last-Event-ID with Number(). Epoch (seconds since 2023, ~1e8) times a
# 100k stride lands around 1e13, which leaves room for 100k events per process.
EPOCH_BASE = 1_700_000_000
EPOCH_STRIDE = 100_000


class EventBus:
    """Fan-out of chat events (SSE) with a replay buffer per chat.

    Event ids are ``epoch * 100_000 + sequence``. The sequence counter lives in
    memory, so after a restart it would begin again at 1 -- and a browser tab
    holding cursor 150 would then silently ignore the next 150 events of the new
    process. The epoch (start time, seconds) makes ids from a restarted server
    strictly larger than anything a previous process emitted.
    """

    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._buffers: dict[str, list[tuple[int, str, dict]]] = defaultdict(list)
        self._seq: dict[str, int] = defaultdict(int)
        self._lock = asyncio.Lock()
        self.epoch = max(1, int(time.time()) - EPOCH_BASE)
        self.dropped = 0  # events skipped because a subscriber's queue was full

    def _next_id(self, chat_id: str) -> int:
        self._seq[chat_id] += 1
        if self._seq[chat_id] >= EPOCH_STRIDE:      # extremely chatty process
            self.epoch += 1
            self._seq.clear()
        return self.epoch * EPOCH_STRIDE + self._seq[chat_id]

    async def publish(self, chat_id: str, event: str, data: dict) -> None:
        async with self._lock:
            seq = self._next_id(chat_id)
            buf = self._buffers[chat_id]
            buf.append((seq, event, data))
            if len(buf) > 2000:
                del buf[:500]
            targets = list(self._subs.get(chat_id, ()))
        for q in targets:
            try:
                q.put_nowait((seq, event, data))
            except asyncio.QueueFull:
                # A consumer that cannot keep up gets a marker rather than a
                # silent gap: the client re-syncs from the REST endpoints.
                self.dropped += 1
                try:
                    q.put_nowait((seq, "resync", {"reason": "queue overflow"}))
                except asyncio.QueueFull:
                    self.dropped += 1

    def epoch_of(self, event_id: int) -> int:
        return int(event_id) // EPOCH_STRIDE

    def subscribe(self, chat_id: str, last_id: int = 0) -> tuple[asyncio.Queue, list]:
        q: asyncio.Queue = asyncio.Queue(maxsize=4000)
        self._subs[chat_id].add(q)
        replay = [e for e in self._buffers.get(chat_id, []) if e[0] > last_id]
        return q, replay

    def unsubscribe(self, chat_id: str, q: asyncio.Queue) -> None:
        self._subs[chat_id].discard(q)

    def current_id(self, chat_id: str) -> int:
        return self.epoch * EPOCH_STRIDE + self._seq[chat_id]

    def forget(self, chat_id: str) -> None:
        """Drop replay buffers for a deleted chat."""
        self._buffers.pop(chat_id, None)
        self._seq.pop(chat_id, None)
        self._subs.pop(chat_id, None)


bus = EventBus()


class JobManager:
    def __init__(self) -> None:
        self._sem = asyncio.Semaphore(settings.max_concurrent_jobs)
        self._procs: dict[str, Any] = {}
        self._done: dict[str, asyncio.Event] = {}
        self._cancelled: set[str] = set()
        self._tasks: dict[str, asyncio.Task] = {}
        self._executor: Executor | None = None
        self._watchdog_task: asyncio.Task | None = None

    # ---------------------------------------------------------------- wiring
    def bind(self, executor: Executor) -> None:
        self._executor = executor

    def start_watchdog(self) -> None:
        if self._watchdog_task is None:
            self._watchdog_task = asyncio.create_task(self._watchdog(), name="mem-watchdog")

    # ------------------------------------------------------------- lifecycle
    def create(self, chat_id: str, tool: str, args: dict, message_id: str | None = None) -> dict:
        job_id = new_id("job")
        jdir = settings.data_dir / "chat" / chat_id / "jobs" / job_id
        jdir.mkdir(parents=True, exist_ok=True)
        now = time.time()
        conn = get_conn()
        conn.execute(
            """INSERT INTO jobs(id, chat_id, message_id, tool, args, status, created_at, dir)
               VALUES (?,?,?,?,?, 'queued', ?, ?)""",
            (job_id, chat_id, message_id, tool, dumps(args), now, str(jdir)),
        )
        job = self.get(job_id)
        assert job is not None
        job["dir"] = str(jdir)
        self._done[job_id] = asyncio.Event()
        return job

    def launch(self, job: dict) -> asyncio.Task:
        task = asyncio.create_task(self._run(job), name=f"job:{job['id']}")
        self._tasks[job["id"]] = task
        return task

    def submit(self, chat_id: str, tool: str, args: dict, message_id: str | None = None) -> dict:
        job = self.create(chat_id, tool, args, message_id)
        self.launch(job)
        return job

    async def _run(self, job: dict) -> None:
        job_id = job["id"]
        chat_id = job["chat_id"]
        if job_id in self._cancelled:
            self._finish(job_id, "killed", None, "cancelled before start")
            return
        try:
            async with self._sem:
                if job_id in self._cancelled:
                    self._finish(job_id, "killed", None, "cancelled before start")
                    return
                now = time.time()
                get_conn().execute(
                    "UPDATE jobs SET status='running', started_at=? WHERE id=?", (now, job_id)
                )
                await bus.publish(chat_id, "job", self.get(job_id) or job)
                if self._executor is None:
                    self._finish(job_id, "failed", None, "no executor bound")
                    return
                await self._executor(self.get(job_id) or job)
                cur = self.get(job_id)
                if cur and cur["status"] not in TERMINAL:
                    self._finish(job_id, "done", 0, None)
        except asyncio.CancelledError:
            self._kill_process(job_id, force=True)
            self._finish(job_id, "killed", None, "application shutdown")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("job %s crashed", job_id)
            self._finish(job_id, "failed", None, str(exc))
        finally:
            self._cancelled.discard(job_id)
            self._tasks.pop(job_id, None)
    # ---------------------------------------------------------------- finish
    MAX_WAITERS = 512

    def _finish(self, job_id: str, status: str, exit_code: int | None, error: str | None) -> None:
        job = self.get(job_id)
        get_conn().execute(
            "UPDATE jobs SET status=?, exit_code=?, error=?, finished_at=? WHERE id=?",
            (status, exit_code, error, time.time(), job_id),
        )
        ev = self._done.get(job_id)
        if ev:
            ev.set()
            # bound the map: keep only waiters someone can still be blocked on
            if len(self._done) > self.MAX_WAITERS:
                for key in [k for k, e in self._done.items() if e.is_set()]:
                    self._done.pop(key, None)
        if job:
            try:
                meta_path = Path(job["dir"]) / "meta.json"
                full = self.get(job_id) or job
                full["log_tail"] = self.read_log(job_id, lines=40)
                meta_path.write_text(json.dumps(full, indent=2))
            except Exception:  # noqa: BLE001
                pass
            try:
                asyncio.get_running_loop().create_task(
                    bus.publish(job["chat_id"], "job", self.public(self.get(job_id) or job))
                )
            except RuntimeError:
                pass

    def finish_external(self, job_id: str, status: str, exit_code: int | None, error: str | None) -> None:
        self._finish(job_id, status, exit_code, error)

    # ----------------------------------------------------------------- query
    def get(self, job_id: str) -> dict | None:
        row = get_conn().execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["args"] = loads(d.get("args"), {})
        return d

    def list(self, chat_id: str, status: str | None = None, limit: int = 50) -> list[dict]:
        if status:
            cur = get_conn().execute(
                "SELECT * FROM jobs WHERE chat_id=? AND status=? ORDER BY created_at DESC LIMIT ?",
                (chat_id, status, limit),
            )
        else:
            cur = get_conn().execute(
                "SELECT * FROM jobs WHERE chat_id=? ORDER BY created_at DESC LIMIT ?",
                (chat_id, limit),
            )
        out = []
        for d in rows(cur):
            d["args"] = loads(d.get("args"), {})
            out.append(self.public(d))
        return out

    def public(self, job: dict) -> dict:
        return {
            "id": job["id"],
            "chat_id": job["chat_id"],
            "message_id": job.get("message_id"),
            "tool": job["tool"],
            "summary": self.summary(job["tool"], job.get("args") or {}),
            "status": job["status"],
            "exit_code": job.get("exit_code"),
            "error": job.get("error"),
            "created_at": job.get("created_at"),
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
        }

    @staticmethod
    def summary(tool: str, args: dict) -> str:
        if tool == "exec_shell":
            cmd = (args.get("command") or "").strip().replace("\n", " ")
            return cmd[:140]
        if tool == "read_skill":
            return str(args.get("name") or "")[:140]
        for key in ("path", "query", "job_id", "display_name"):
            if args.get(key):
                return str(args[key])[:140]
        return ""

    # ------------------------------------------------------------------ logs
    def read_log(self, job_id: str, lines: int = 60, max_chars: int = 64000) -> dict:
        job = self.get(job_id)
        if not job:
            return {"stdout": "", "stderr": ""}
        base = Path(job["dir"])
        out = {"stdout": _tail(base / "stdout.log", lines, max_chars),
               "stderr": _tail(base / "stderr.log", lines, max_chars)}
        return out

    # ------------------------------------------------------------------ kill
    def kill(self, job_id: str, force: bool = False) -> dict | None:
        """Cancel a job and return its row (kept sync for the API's callers).

        The actual signalling happens in a task so the escalation can be async;
        `kill` still marks the job cancelled immediately, which is what the
        executors check before starting a process.
        """
        job = self.get(job_id)
        if not job:
            return None
        if job["status"] in TERMINAL:
            return self.public(job)
        self._cancelled.add(job_id)
        try:
            asyncio.get_running_loop().create_task(self.kill_async(job_id, force))
        except RuntimeError:  # no loop (tests): do it inline
            self._kill_process(job_id, force=True)
            self._finish(job_id, "killed", None, "killed")
        return self.get(job_id)

    async def kill_async(self, job_id: str, force: bool = False) -> dict | None:
        job = self.get(job_id)
        if not job or job["status"] in TERMINAL:
            return self.public(job) if job else None
        self._cancelled.add(job_id)
        if force:
            self._kill_process(job_id, force=True)
            self._finish(job_id, "killed", None, "SIGKILL")
            return self.get(job_id)
        self._kill_process(job_id, force=False)
        deadline = time.time() + settings.job_grace_seconds
        while time.time() < deadline:
            cur = self.get(job_id)
            if cur is None or cur["status"] in TERMINAL:
                return cur
            await asyncio.sleep(0.25)
        self._kill_process(job_id, force=True)
        self._finish(job_id, "killed", None, "SIGKILL after SIGTERM timeout")
        return self.get(job_id)

    def _kill_process(self, job_id: str, force: bool) -> None:
        proc = self._procs.get(job_id)
        if proc is None:
            return
        sig = signal.SIGKILL if force else signal.SIGTERM
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except ProcessLookupError:
            return
        except Exception:  # noqa: BLE001
            try:
                proc.send_signal(sig)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ wait
    async def wait(self, job_id: str, timeout: float) -> dict | None:
        ev = self._done.get(job_id)
        if ev is None:
            job = self.get(job_id)
            if job is None or job["status"] in TERMINAL:
                return job
            ev = asyncio.Event()
            self._done[job_id] = ev
            if job["status"] in TERMINAL:
                ev.set()
        try:
            await asyncio.wait_for(ev.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        return self.get(job_id)

    # -------------------------------------------------------------- watchdog
    async def _watchdog(self) -> None:
        import psutil

        log.info("memory watchdog armed: %s MB job budget (container total %s MB)",
                 settings.job_mem_budget_mb, settings.mem_watchdog_mb)
        while True:
            await asyncio.sleep(2)
            try:
                if not self._procs:
                    continue
                usage: dict[str, int] = {}
                for job_id, proc in list(self._procs.items()):
                    if proc.poll() is not None:
                        continue
                    total = 0
                    try:
                        p = psutil.Process(proc.pid)
                        total += p.memory_info().rss
                        for child in p.children(recursive=True):
                            try:
                                total += child.memory_info().rss
                            except psutil.Error:
                                pass
                    except psutil.Error:
                        continue
                    usage[job_id] = total
                if usage and sum(usage.values()) > settings.job_mem_budget_mb * 1024 * 1024:
                    worst = max(usage, key=lambda k: usage[k])
                    log.warning("watchdog: killing %s (%s MB of a %s MB job budget)",
                                worst, usage[worst] // 1024**2, settings.job_mem_budget_mb)
                    self._kill_process(worst, force=True)
                    self._finish(worst, "killed_oom", None,
                                 f"memory watchdog: job used {usage[worst] // 1024**2} MB, "
                                 f"total over the {settings.job_mem_budget_mb} MB job budget")
            except Exception:  # noqa: BLE001
                log.exception("watchdog tick failed")

    # ------------------------------------------------------------- bookkeeping
    def running_count(self) -> int:
        row = get_conn().execute(
            "SELECT COUNT(*) c FROM jobs WHERE status IN ('running','queued')"
        ).fetchone()
        return int(row["c"])

    async def shutdown(self) -> None:
        for job_id in list(self._procs):
            self._kill_process(job_id, force=True)
        for task in list(self._tasks.values()):
            task.cancel()


def _tail(path: Path, lines: int, max_chars: int) -> str:
    if not path.exists():
        return ""
    try:
        size = path.stat().st_size
        chunk = min(size, 512 * 1024)
        with open(path, "rb") as fh:
            fh.seek(size - chunk)
            data = fh.read().decode("utf-8", "replace")
        out = "\n".join(data.splitlines()[-lines:])
        if len(out) > max_chars:
            out = out[-max_chars:]
        return out
    except Exception:  # noqa: BLE001
        return ""


jobs = JobManager()
