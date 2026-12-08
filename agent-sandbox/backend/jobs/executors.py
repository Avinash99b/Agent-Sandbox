"""Tool executors. Every tool call is a job; these run inside one.

`run_job(job)` is bound to the job manager. Each branch finishes the job with
`jobs.finish_external(...)` and writes its human-visible output to the job's
stdout/stderr logs so the UI and the model read the same bytes.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from ..config import settings
from ..files_util import claim_present_path, guess_mime, register_file
from . import fsops, sandbox
from .errors import PathError
from .manager import jobs
from .paths import rel_to_workspace, safe_name, workspace_dir

MAX_READ_BYTES = 256 * 1024
WRITE_DIRECT_LIMIT = 48 * 1024 * 1024


def _log(job: dict, stream: str, text: str) -> None:
    path = Path(job["dir"]) / f"{stream}.log"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


# --------------------------------------------------------------------- shell

async def _exec_shell(job: dict) -> None:
    args = job.get("args") or {}
    command = (args.get("command") or "").strip()
    if not command:
        jobs.finish_external(job["id"], "failed", None, "command is required")
        return
    timeout = int(args.get("timeout_seconds") or settings.job_timeout_default)
    timeout = max(5, min(timeout, 3600))

    ws = workspace_dir(job["chat_id"])
    cwd_raw = args.get("cwd") or "."
    try:
        cwd_path = fsops.resolve_dir(job["chat_id"], cwd_raw)
    except PathError as exc:
        jobs.finish_external(job["id"], "failed", None, str(exc))
        return
    inner_cwd = "/workspace" + ("" if cwd_path == ws else "/" + str(cwd_path.relative_to(ws)))

    plan = sandbox.build_command(job["chat_id"], ws, command, inner_cwd)
    _log(job, "stdout", f"$ {command}\n")
    _log(job, "stderr", f"[sandbox {sandbox.BWRAP_MODE}] cwd={inner_cwd}\n")

    try:
        proc = sandbox.popen(
            plan,
            (Path(job["dir"]) / "stdout.log", Path(job["dir"]) / "stderr.log"),
            mem_mb=max(64, settings.mem_watchdog_mb - 32),
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001
        jobs.finish_external(job["id"], "failed", None, f"failed to start: {exc}")
        return

    # N17: a kill that landed between `_run` starting and this line must stop the
    # process we just spawned, otherwise it runs on unwatched and unkillable.
    if (jobs.get(job["id"]) or {}).get("status") in {"killed", "killed_oom"}:
        jobs._kill_process(job["id"], force=True)
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
        for fh in getattr(proc, "_log_handles", ()):
            try:
                fh.close()
            except Exception:  # noqa: BLE001
                pass
        return
    jobs._procs[job["id"]] = proc
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    killed_for_timeout = False
    # RLIMIT_NPROC is uid-wide, so capping it in the child kills the *app's* next
    # fork instead of the bomb. Watch the uid's thread count from here instead.
    baseline = sandbox.uid_threads()
    forked_out = False
    while proc.poll() is None:
        if jobs.get(job["id"])["status"] in {"killed", "killed_oom"}:
            break
        if not forked_out and sandbox.fork_guard(baseline):
            forked_out = True
            _log(job, "stderr", f"\n[killed] process limit: uid thread count "
                                f"rose above {baseline}+{sandbox.FORK_GUARD_HEADROOM}")
            jobs._kill_process(job["id"], force=True)
            break
        if loop.time() > deadline:
            killed_for_timeout = True
            jobs._kill_process(job["id"], force=True)
            break
        await asyncio.sleep(0.2)
    try:
        # blocking wait off the event loop: this used to stall SSE for up to 5 s
        rc = await asyncio.to_thread(proc.wait, 5)
    except Exception:  # noqa: BLE001
        rc = -9
    jobs._procs.pop(job["id"], None)
    for fh in getattr(proc, "_log_handles", ()):
        try:
            fh.close()
        except Exception:  # noqa: BLE001
            pass

    cur = jobs.get(job["id"])
    if cur and cur["status"] in {"killed", "killed_oom"}:
        return  # kill path already finished the job
    if killed_for_timeout:
        _log(job, "stderr", f"\n[killed] timeout after {timeout}s")
        jobs.finish_external(job["id"], "failed", rc, f"timeout after {timeout}s")
        return
    if forked_out:
        jobs.finish_external(job["id"], "killed_oom", rc,
                             "killed: spawned too many processes")
        return
    jobs.finish_external(job["id"], "done" if rc == 0 else "failed", rc,
                         None if rc == 0 else f"exit code {rc}")


# --------------------------------------------------------------- file tools

def _sniff_text(fd: int, size: int) -> bool:
    """Text = decodes as UTF-8 and has no NULs in the first block."""
    head = os.pread(fd, 4096, 0)
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        # a multi-byte character cut at the 4096 boundary is fine
        if exc.start >= 4000:
            return True
        return False
    return True


async def _read_file(job: dict) -> None:
    args = job.get("args") or {}
    try:
        fd, name = fsops.open_for_read(job["chat_id"], args.get("path"))
    except PathError as exc:
        jobs.finish_external(job["id"], "failed", None, str(exc))
        return
    try:
        st = os.fstat(fd)
        size = st.st_size
        mime = guess_mime(name)
        if not _sniff_text(fd, size):
            _log(job, "stdout", f"[binary file] {name} · {mime} · {size} bytes")
            jobs.finish_external(job["id"], "done", 0, None)
            return
        offset = max(1, int(args.get("offset") or 1))
        limit = max(1, min(int(args.get("limit") or 2000), 5000))
        # read through the same fd we validated, capped before it is decoded
        raw = await asyncio.to_thread(os.pread, fd, min(size, MAX_READ_BYTES), 0)
    finally:
        os.close(fd)
    lines = raw.decode("utf-8", errors="replace").splitlines()
    chunk = lines[offset - 1 : offset - 1 + limit]
    if not chunk and offset > 1:
        _log(job, "stdout", f"(no lines at offset {offset}; {len(lines)} lines in file)")
    else:
        _log(job, "stdout", "\n".join(f"{offset + i:>5}| {ln}" for i, ln in enumerate(chunk)))
    jobs.finish_external(job["id"], "done", 0, None)


async def _write(job: dict, append: bool) -> None:
    args = job.get("args") or {}
    raw_path = args.get("path")
    content = args.get("content")
    if not raw_path:
        jobs.finish_external(job["id"], "failed", None, "path is required")
        return
    if content is None:
        content = ""
    if not isinstance(content, str):
        content = json.dumps(content, indent=2)
    if len(content.encode()) > WRITE_DIRECT_LIMIT:
        jobs.finish_external(job["id"], "failed", None, "content too large; use exec_shell instead")
        return

    def _write_sync() -> tuple[int, Path]:
        # the fd is opened and used in one go: nothing can be swapped underneath
        fd, _name = fsops.open_for_write(job["chat_id"], raw_path, append=append)
        try:
            data = content.encode()
            while data:
                written = os.write(fd, data)
                data = data[written:]
            size = os.fstat(fd).st_size
            real = Path(os.readlink(f"/proc/self/fd/{fd}"))
            return size, real
        finally:
            os.close(fd)

    try:
        size, real = await asyncio.to_thread(_write_sync)
    except PathError as exc:
        jobs.finish_external(job["id"], "failed", None, str(exc))
        return
    except OSError as exc:
        jobs.finish_external(job["id"], "failed", None, f"write failed: {exc}")
        return
    rel = rel_to_workspace(job["chat_id"], real)
    # bookkeeping only: if the sandbox removed the file again, the write still
    # happened, so this must never turn a success into a failure
    try:
        register_file(job["chat_id"], "workspace", real, name=Path(real).name,
                      rel_path=rel, must_exist=False)
    except Exception:  # noqa: BLE001
        pass
    _log(job, "stdout", f"{'appended to' if append else 'wrote'} /workspace/{rel} ({size} bytes)")
    jobs.finish_external(job["id"], "done", 0, None)


# --------------------------------------------------------------- present

def _copy_into_present(chat_id: str, rel: str, display: str) -> tuple[str, str]:
    """Copy (never move) a workspace file into present/ under a unique name.

    The copy reads through the validated fd; `rel` is the path *as the model
    wrote it*, so the workspace cannot be swapped between check and copy.
    """
    dest = claim_present_path(chat_id, display)  # O_EXCL, so no clobbering
    name = fsops.copy_out(chat_id, rel, dest)
    return dest.name, name


async def _present_file(job: dict) -> None:
    args = job.get("args") or {}
    src_rel = args.get("path")
    try:
        fsops.stat_in_workspace(job["chat_id"], src_rel)
    except PathError as exc:
        jobs.finish_external(job["id"], "failed", None, str(exc))
        return
    display = safe_name(args.get("display_name") or fsops.safe_name_for(src_rel))
    try:
        dest_name, src_name = await asyncio.to_thread(
            _copy_into_present, job["chat_id"], src_rel, display
        )
    except PathError as exc:
        jobs.finish_external(job["id"], "failed", None, str(exc))
        return
    except OSError as exc:
        jobs.finish_external(job["id"], "failed", None, f"copy failed: {exc}")
        return
    from .paths import present_dir

    dest = present_dir(job["chat_id"]) / dest_name
    try:
        real = fsops.file_path(job["chat_id"], src_rel)
    except PathError:
        real = None
    rel = rel_to_workspace(job["chat_id"], real) if real else fsops.safe_name_for(src_rel)
    f = register_file(job["chat_id"], "presented", dest, name=display, rel_path=rel)
    payload = {"file": {"id": f["id"], "name": f["name"], "size": f["size"],
                        "mime": f["mime"], "kind": f["kind"]}}
    _log(job, "stdout", json.dumps({"published": payload["file"]}))
    jobs.finish_external(job["id"], "done", 0, None)
    # tell the UI a file card appeared
    from .manager import bus

    asyncio.get_running_loop().create_task(bus.publish(job["chat_id"], "file", {
        **payload["file"], "chat_id": job["chat_id"], "created_at": time.time(),
        "ext": dest.suffix.lstrip(".").upper(), "previewable": True,
    }))


# --------------------------------------------------------------- job tools

async def _get_jobs(job: dict) -> None:
    args = job.get("args") or {}
    listing = jobs.list(job["chat_id"], args.get("status"), int(args.get("limit") or 20))
    _log(job, "stdout", json.dumps(listing, indent=2))
    jobs.finish_external(job["id"], "done", 0, None)


async def _get_job_info(job: dict) -> None:
    args = job.get("args") or {}
    target = jobs.get(args.get("job_id") or "")
    if not target:
        jobs.finish_external(job["id"], "failed", None, "unknown job_id")
        return
    wait_s = max(0, min(float(args.get("wait_seconds") or 0), 60))
    tail = int(args.get("tail_lines") or 60)
    if wait_s and target["status"] not in {"done", "failed", "killed", "killed_oom", "lost"}:
        target = await jobs.wait(target["id"], wait_s) or target
    info = jobs.public(target)
    info["stdout_tail"] = jobs.read_log(target["id"], tail)["stdout"]
    info["stderr_tail"] = jobs.read_log(target["id"], tail)["stderr"]
    _log(job, "stdout", json.dumps(info, indent=2))
    jobs.finish_external(job["id"], "done", 0, None)


async def _kill_job(job: dict) -> None:
    args = job.get("args") or {}
    target = jobs.get(args.get("job_id") or "")
    if not target or target["chat_id"] != job["chat_id"]:
        jobs.finish_external(job["id"], "failed", None, "unknown job_id in this chat")
        return
    result = jobs.kill(target["id"], bool(args.get("forceKill")))
    _log(job, "stdout", json.dumps(result, default=str, indent=2))
    jobs.finish_external(job["id"], "done", 0, None)


# ------------------------------------------------------------------ skills

async def _read_skill(job: dict) -> None:
    """Serve one library reference card from `skills/` to the model.

    Not a sandbox job: it reads a shipped file in the app process, so it is
    instant and cannot touch the workspace. Path traversal is impossible because
    the name must match a card that already lives under `settings.skills_dir`.
    """
    from ..agent.skills import load_skill

    args = job.get("args") or {}
    found, text = load_skill(args.get("name") or "")
    if not found:
        _log(job, "stdout", text)
        jobs.finish_external(job["id"], "failed", None, text.splitlines()[0])
        return
    _log(job, "stdout", text)
    jobs.finish_external(job["id"], "done", 0, None)


# --------------------------------------------------------------- web search

async def _web_search(job: dict) -> None:
    from ..agent.search import web_search

    args = job.get("args") or {}
    query = (args.get("query") or "").strip()
    if not query:
        jobs.finish_external(job["id"], "failed", None, "query is required")
        return
    results = await web_search(query)
    _log(job, "stdout", json.dumps({"query": query, "results": results}, indent=2)[:120000])
    jobs.finish_external(job["id"], "done", 0, None)


EXECUTORS = {
    "exec_shell": _exec_shell,
    "read_file": _read_file,
    "write_file": lambda job: _write(job, append=False),
    "append_file": lambda job: _write(job, append=True),
    "present_file": _present_file,
    "get_jobs": _get_jobs,
    "get_job_info": _get_job_info,
    "kill_job": _kill_job,
    "web_search": _web_search,
    "read_skill": _read_skill,
}


async def run_job(job: dict) -> None:
    fn = EXECUTORS.get(job["tool"])
    if fn is None:
        jobs.finish_external(job["id"], "failed", None, f"unknown tool {job['tool']}")
        return
    await fn(job)


def result_for_model(job_id: str) -> dict:
    """Compact tool result handed back to the model."""
    job = jobs.get(job_id)
    if not job:
        return {"error": "job vanished"}
    if job["status"] in {"queued", "running"}:
        return {
            "status": "running",
            "job_id": job_id,
            "message": f"Still running after {settings.job_grace_seconds}s. "
                       "Use get_job_info with wait_seconds to collect it.",
        }
    logs = jobs.read_log(job_id, lines=400, max_chars=settings.tool_output_tail_kb * 1024)
    out = {
        "status": job["status"],
        "job_id": job_id,
        "tool": job["tool"],
        "exit_code": job["exit_code"],
    }
    if job["status"] == "killed_oom":
        out["error"] = job["error"]
        out["hint"] = "Job was killed by the memory watchdog. Retry with a lighter command."
    elif job["error"]:
        out["error"] = job["error"]
    if logs["stdout"]:
        out["stdout_tail"] = logs["stdout"]
    if logs["stderr"]:
        out["stderr_tail"] = logs["stderr"]
    out["log_truncated_to_kb"] = settings.tool_output_tail_kb
    return out
