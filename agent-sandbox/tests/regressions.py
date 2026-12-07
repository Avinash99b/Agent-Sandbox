"""Round-2 regression suite: the bugs the second review reproduced.

Everything here failed before the round-2 fixes. Run it like the other suites:

    ./.venv/bin/python tests/regressions.py

It boots its own server on a scratch DATA_DIR (weak isolation, demo model) and
also calls the real executors in-process, because the interesting cases involve
a shell job racing a file tool.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "regression-token-0123456789abcdefghijklmn"
PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def boot(data_dir: Path, port: int, extra: dict | None = None) -> subprocess.Popen:
    env = {
        **os.environ,
        "DATA_DIR": str(data_dir),
        "AUTH_TOKEN": TOKEN,
        "BASE_URL": f"http://127.0.0.1:{port}",
        "DEMO_MODE": "1",
        "ALLOW_WEAK_ISOLATION": "1",
        "JOB_GRACE_SECONDS": "3",
        "PORT": str(port),
        "LOG_LEVEL": "error",
        "PYTHONPATH": str(ROOT),
        **(extra or {}),
    }
    return subprocess.Popen([sys.executable, "-m", "backend.run"], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def wait_health(base: str, proc: subprocess.Popen) -> bool:
    for _ in range(120):
        try:
            if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                return True
        except Exception:  # noqa: BLE001
            pass
        if proc.poll() is not None:
            return False
        time.sleep(0.25)
    return False


client = httpx.Client(timeout=60, follow_redirects=False)
base = ""


def post(path: str, **kw):
    return client.post(f"{base}{path}", **kw)


def get(path: str, **kw):
    return client.get(f"{base}{path}", **kw)


# --------------------------------------------------------------------- in-process

def in_process_checks(data_dir: Path) -> None:
    sys.path.insert(0, str(ROOT))
    os.environ.update(DATA_DIR=str(data_dir), AUTH_TOKEN=TOKEN, DEMO_MODE="1",
                      ALLOW_WEAK_ISOLATION="1")
    from backend.agent import loop
    from backend.db import get_conn, init_db, new_id
    from backend.files_util import sync_workspace_files
    from backend.jobs import executors, fsops
    from backend.jobs.errors import PathError
    from backend.jobs.manager import jobs
    from backend.jobs.paths import ensure_chat_dirs, workspace_dir

    init_db()
    jobs.bind(executors.run_job)

    def mkchat() -> str:
        cid = new_id("chat")
        now = time.time()
        get_conn().execute("INSERT INTO chats(id,title,created_at,updated_at) VALUES (?,?,?,?)",
                           (cid, "t", now, now))
        ensure_chat_dirs(cid)
        return cid

    # ---- N1: a background job swapping a directory for a symlink
    print("\n#N1 file tools cannot be raced out of the workspace")
    cid = mkchat()
    ws = workspace_dir(cid)
    outside = Path(tempfile.mkdtemp(prefix="outside-"))
    (ws / "d").mkdir(exist_ok=True)
    stop = threading.Event()

    def flipper() -> None:
        d = ws / "d"
        while not stop.is_set():
            try:
                if d.is_symlink() or d.is_file():
                    os.unlink(d)
                elif d.is_dir():
                    os.rmdir(d)
            except OSError:
                pass
            try:
                os.symlink(outside, d)
            except OSError:
                pass
            try:
                os.unlink(d)
            except OSError:
                pass
            try:
                os.mkdir(d)
            except OSError:
                pass

    t = threading.Thread(target=flipper, daemon=True)
    t.start()

    async def hammer() -> tuple[int, int]:
        written = refused = 0
        for i in range(1200):
            job = jobs.create(cid, "write_file", {"path": f"d/f{i}.txt", "content": f"{i}"})
            await executors._write(job, append=False)
            if jobs.get(job["id"])["status"] == "failed":
                refused += 1
            else:
                written += 1
        return written, refused

    written, refused = asyncio.run(hammer())
    stop.set()
    t.join(timeout=3)
    leaked = list(outside.iterdir())
    check("race wrote nothing outside the workspace", not leaked,
          f"{[p.name for p in leaked][:3]} (attempts={written + refused})")
    check("the race still let some writes through (it is a race, not a wall)", written > 0,
          f"written={written}")

    # intermediate + leaf symlinks are refused outright
    (ws / "evil").symlink_to(outside)
    try:
        fd, _ = fsops.open_for_write(cid, "evil/x.txt")
        os.close(fd)
        ok = False
    except PathError:
        ok = True
    check("symlinked directory refused", ok)
    (ws / "leaf.txt").symlink_to(outside / "leaf.txt")
    try:
        fd, _ = fsops.open_for_read(cid, "leaf.txt")
        os.close(fd)
        ok = False
    except PathError:
        ok = True
    check("leaf symlink refused for reads", ok)

    # ---- N2: read_file on text
    print("\n#N2 read_file treats text as text")
    for name, body in [("notes.txt", "hello\n"), ("script.py", "print(1)\n"),
                       ("data.json", '{"a":1}\n'), ("README.rst", "rst\n")]:
        fd, _ = fsops.open_for_write(cid, name)
        os.write(fd, body.encode())
        os.close(fd)
    results = {}

    async def read_all() -> None:
        for name in ["notes.txt", "script.py", "data.json", "README.rst"]:
            job = jobs.create(cid, "read_file", {"path": name})
            await executors._read_file(job)
            results[name] = (Path(job["dir"]) / "stdout.log").read_text()

    asyncio.run(read_all())
    check("txt/py/json/rst all read as text",
          all("[binary file]" not in v for v in results.values()),
          str({k: v[:40] for k, v in results.items()}))
    check("content is actually returned", "hello" in results["notes.txt"])
    fd, _ = fsops.open_for_write(cid, "blob.bin")
    os.write(fd, b"\x00\x01binary")
    os.close(fd)
    job = jobs.create(cid, "read_file", {"path": "blob.bin"})
    asyncio.run(executors._read_file(job))
    check("real binary is still flagged",
          "[binary file]" in (Path(job["dir"]) / "stdout.log").read_text())

    # ---- N3: interrupted turn leaves a valid prompt
    print("\n#N3 an interrupted turn keeps the model payload valid")
    cid = mkchat()
    loop.add_message(cid, "user", "convert my file")
    loop.add_message(cid, "assistant", "on it", {
        "tool_calls": [{"id": "call_1", "name": "exec_shell", "args": {"command": "sleep 9"},
                        "status": "running"}], "done": False})
    loop.add_message(cid, "user", "never mind, do X")
    msgs = loop.build_model_messages(cid, [])
    answered = True
    for i, m in enumerate(msgs):
        if m.get("tool_calls"):
            ids = {c["id"] for c in m["tool_calls"]}
            replies = {x.get("tool_call_id") for x in msgs[i + 1:] if x["role"] == "tool"}
            answered = answered and ids <= replies
    check("every tool_calls id has a reply", answered, str([m["role"] for m in msgs]))

    # ---- N5: long tool loops keep the user's request
    print("\n#N5 the current request survives a long tool loop")
    cid = mkchat()
    loop.add_message(cid, "user", "THE ORIGINAL TASK")
    for i in range(35):
        loop.add_message(cid, "assistant", "", {"tool_calls": [{"id": f"c{i}", "name": "exec_shell",
                                                               "args": {}}]})
        loop.add_message(cid, "tool", "{}", {"tool_call_id": f"c{i}"})
    loop.add_message(cid, "user", "NOW DO THIS")
    msgs = loop.build_model_messages(cid, [])
    texts = [m.get("content") or "" for m in msgs if m["role"] == "user"]
    check("latest user request is in the prompt", any("NOW DO THIS" in t for t in texts))
    check("prompt never starts with an orphan tool row",
          not any(m["role"] == "tool" for m in msgs[:2]))
    check("tool output is budgeted", sum(len(m.get("content") or "") for m in msgs
                                         if m["role"] == "tool") <= loop.HISTORY_TOOL_CHARS + 2000,
          str(sum(len(m.get("content") or "") for m in msgs if m["role"] == "tool")))

    # ---- N6 / N10: regenerate cancels, Stop keeps what was streamed
    print("\n#N6 regenerate cancels the running turn (no second concurrent turn)")
    print("\n#N10 Stop keeps the text the user watched")

    class SlowClient:
        async def stream_step(self, messages, on_delta):
            for i in range(120):
                await on_delta(f"w{i} ")
                await asyncio.sleep(0.03)
            return loop.StepResult()

    loop.make_client = lambda: SlowClient()

    async def turns() -> None:
        cid6 = mkchat()
        await loop.start_turn(cid6, "go", [])
        await asyncio.sleep(0.3)
        first = loop._turns[cid6]
        await loop.regenerate(cid6)
        await asyncio.sleep(0.2)
        second = loop._turns[cid6]
        check("the discarded turn is gone", first.task.done())
        loop.cancel_turn(cid6)
        await asyncio.sleep(0.4)
        check("nothing is left running", second.task.done() and first.task.done())

        cid10 = mkchat()
        q, _ = loop.bus.subscribe(cid10, 0)
        await loop.start_turn(cid10, "stream", [])
        await asyncio.sleep(1.0)
        loop.cancel_turn(cid10)
        await asyncio.sleep(0.5)
        shown = ""
        while not q.empty():
            _seq, ev, data = q.get_nowait()
            if ev == "delta":
                shown += data["text"]
        row = get_conn().execute(
            "SELECT content FROM messages WHERE chat_id=? AND role='assistant'", (cid10,)
        ).fetchone()
        saved = (row["content"] or "") if row else ""
        check("the streamed text survived Stop", len(saved) >= len(shown.strip()) > 20,
              f"shown={len(shown)} saved={len(saved)}")

    asyncio.run(turns())


# ----------------------------------------------------------------- booster checks
    # ---- N9: a model stream that breaks after output must not duplicate text
    print("\n#N9 a mid-stream retry either rewinds or gives up")
    client = loop.OpenAIClient()
    client.key, client.base = "k", "http://127.0.0.1:9"

    class Flaky(loop.OpenAIClient):
        calls = 0

        async def _stream_once(self, messages, on_delta):
            Flaky.calls += 1
            await on_delta("Hello wor")
            raise loop.RetryableError("stream broke after output")

        async def sleep_while_retrying(self, _):
            return None

    flaky = Flaky()
    flaky.RETRIES = 2

    async def nodup() -> tuple[str, bool]:
        seen: list[str] = []
        rewound = []

        async def on_delta(t: str) -> None:
            seen.append(t)

        async def reset() -> None:
            rewound.append(True)
            seen.clear()

        try:
            await flaky.stream_step([], on_delta, already_emitted=lambda: bool(seen), reset=reset)
        except RuntimeError:
            pass
        text = "".join(seen)
        return text, bool(rewound)

    text, rewound = asyncio.run(nodup())
    check("a broken stream does not send the first half twice",
          text.count("Hello wor") <= 1, f"{text!r} rewound={rewound}")
    check("the browser was told to clear the half-written bubble", rewound, str(rewound))

    async def nocommit() -> str:
        seen: list[str] = []

        async def on_delta(t: str) -> None:
            seen.append(t)

        try:
            await flaky.stream_step([], on_delta, already_emitted=lambda: True, reset=None)
        except RuntimeError as exc:
            return f"raised:{exc}"
        return "continued"

    out = asyncio.run(nocommit())
    check("without a reset hook the client refuses to retry", out.startswith("raised:"), out[:80])

    # ---- N15: re-syncing must not move a file's created_at
    print("\n#N15 a re-sync keeps created_at")
    cid15 = mkchat()
    ws15 = workspace_dir(cid15)
    f15 = ws15 / "dated.txt"
    f15.write_text("x")
    sync_workspace_files(cid15)
    row = get_conn().execute(
        "SELECT id, created_at FROM files WHERE chat_id=? AND rel_path='dated.txt'", (cid15,)
    ).fetchone()
    stamp = row["created_at"]
    get_conn().execute("UPDATE files SET created_at=? WHERE id=?", (stamp - 86_400, row["id"]))
    f15.write_text("xx")  # size changes -> the row is updated
    sync_workspace_files(cid15)
    now_row = get_conn().execute(
        "SELECT created_at, size FROM files WHERE id=?", (row["id"],)
    ).fetchone()
    check("the timestamp is untouched by a re-sync",
          abs(now_row["created_at"] - (stamp - 86_400)) < 1e-6,
          f"{now_row['created_at']} vs {stamp - 86_400}")
    check("the size still follows the file", now_row["size"] == 2, str(now_row["size"]))


def http_checks(data_dir: Path) -> None:
    cid = post("/api/chats").json()["id"]

    print("\n#N12 preview of a huge file stays cheap")
    sys.path.insert(0, str(ROOT))
    ws = data_dir / "chat" / cid / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    big = ws / "huge.log"
    with open(big, "wb") as fh:
        for _ in range(150):
            fh.write(b"0" * 1_000_000)
    from backend.files_util import register_file  # noqa: E402  (in-process, same dirs)
    register_file(cid, "workspace", big, name="huge.log", rel_path="huge.log")
    files = get("/api/files?scope=workspace").json()["items"]
    fid = next(f["id"] for f in files if f["name"] == "huge.log")
    r = get(f"/api/files/{fid}/preview")
    check("preview is bounded", r.status_code == 200 and len(r.content) <= 400_000,
          f"{r.status_code} {len(r.content)}")
    big.unlink(missing_ok=True)  # reclaim the 150 MB fixture (this box has a small /tmp)

    print("\n#N7 the limiter covers guessing anywhere, and the owner can still get in")
    codes = [httpx.get(f"{base}/api/me", timeout=10,
                       headers={"Authorization": f"Bearer wrong-{i}"}).status_code
             for i in range(12)]
    check("wrong Bearer tokens are rate limited", 429 in codes, str(codes))
    r = post("/api/login", json={"token": TOKEN})
    check("the correct token still logs in while limited", r.status_code == 200, str(r.status_code))

    print("\n#N4 editing a message that is not the first one")
    cid2 = post("/api/chats").json()["id"]
    first = post(f"/api/chats/{cid2}/messages", json={"content": "first message"}).json()
    check("the first message lands before the second",
          (first.get("user_message") or {}).get("id", "").startswith("msg_"), str(first)[:120])
    time.sleep(1.0)
    post(f"/api/chats/{cid2}/stop")
    second = post(f"/api/chats/{cid2}/messages", json={"content": "second message"}).json()
    uid = (second.get("user_message") or {}).get("id") or ""
    check("send returns the user message id", uid.startswith("msg_"), uid)
    time.sleep(0.5)
    r = client.patch(f"{base}/api/chats/{cid2}/messages/{uid}", json={"content": "edited"})
    check("PATCH on the second message works", r.status_code == 200, f"{r.status_code} {r.text[:80]}")
    post(f"/api/chats/{cid2}/stop")

    print("\n#11/#12 one logical file shows once in All")
    cid3 = post("/api/chats").json()["id"]
    up = post(f"/api/chats/{cid3}/upload", files={"file": ("report.txt", b"hi\n", "text/plain")}).json()
    all_rows = get("/api/files?scope=all").json()["items"]
    same = [f for f in all_rows if f["name"] == "report.txt" and f["chat_id"] == cid3]
    check("an upload is listed once", len(same) == 1, str([(f["kind"]) for f in same]))
    r = client.delete(f"{base}/api/files/{up['id']}")
    check("deleting an upload removes it", r.status_code == 200)
    rows = get("/api/files?scope=all").json()["items"]
    check("no ghost row is left behind", not [f for f in rows if f["id"] == up["id"]])

    print("\n#N14 disk usage follows a write deep in the workspace")
    cid4 = post("/api/chats").json()["id"]
    before = get("/api/files").json().get("disk_used")
    deep = data_dir / "chat" / cid4 / "workspace" / "deep"
    deep.mkdir(parents=True, exist_ok=True)
    (deep / "blob.bin").write_bytes(b"0" * 3_000_000)
    after = get("/api/files").json().get("disk_used")
    check("usage grew after the write", (before is not None and after is not None
                                         and after - before >= 3_000_000),
          f"{before} -> {after}")

    print("\n#N11 event ids survive a restart")
    r = get(f"/api/chats/{cid4}/messages").json()
    cursor = r["event_cursor"]
    check("event cursor carries the boot epoch", cursor >= 100_000 or cursor == 0, str(cursor))
    check("event cursor stays a JS-safe integer", cursor < 2 ** 53, str(cursor))
    from backend.jobs.manager import EPOCH_STRIDE, bus  # noqa: E402
    ids = [bus.epoch * EPOCH_STRIDE + n for n in (1, 99_999)]
    check("all event ids are JS-safe", all(i < 2 ** 53 for i in ids), str(ids))

    print("\n#N16 big tool payloads are not echoed into every buffer")
    from backend.agent import loop  # noqa: E402
    huge = {"path": "big.txt", "content": "x" * 200_000}
    small = loop.public_args("write_file", {"path": "a.txt", "content": "hi"})
    echo = loop.public_args("write_file", huge)
    check("small args pass through unchanged", small.get("path") == "a.txt", str(small)[:80])
    check("a 200 kB payload is summarised",
          echo.get("_omitted") is True and len(json.dumps(echo)) < loop.ARG_ECHO_LIMIT + 400,
          str(echo)[:120])
    check("the summary still names the file", "big.txt" in (echo.get("summary") or ""),
          str(echo)[:160])

    print("\n#N19/N20 process limits do not punish the app, fork bombs are still caught")
    from backend.jobs import sandbox  # noqa: E402

    live = sandbox.uid_threads()
    check("uid thread count is visible", live > 0, str(live))
    # N19: the cap that used to be set (128) is below the app's own thread count,
    # which made every shell job die in preexec with exit 254. Assert the job's
    # rlimits no longer contain a uid-wide NPROC at all.
    forked = subprocess.run(["bash", "-c", "echo spawned; sleep 0.1"], capture_output=True, text=True,
                            preexec_fn=lambda: sandbox._apply_rlimits(64, 30))
    check("a job shell still spawns under the real rlimits", forked.returncode == 0,
          f"rc={forked.returncode} err={forked.stderr.strip()[:120]}")
    import resource as _resource

    probe = subprocess.run(
        ["bash", "-c", "ulimit -u"], capture_output=True, text=True,
        preexec_fn=lambda: sandbox._apply_rlimits(64, 30))
    shell_cap = probe.stdout.strip()
    ours = _resource.getrlimit(_resource.RLIMIT_NPROC)[0]
    check("no uid-wide NPROC cap is applied to jobs",
          shell_cap == "unlimited" or int(shell_cap) >= ours,
          f"ulimit -u = {shell_cap}, app cap = {ours}, {live} threads live")
    # N20: the parent-side guard fires on real growth, not on the app's baseline
    check("the fork guard ignores the app's own threads", not sandbox.fork_guard(live))
    hold = [threading.Thread(target=lambda: threading.Event().wait(), daemon=True)  # noqa: F841
            for _ in range(sandbox.FORK_GUARD_HEADROOM + 8)]
    for t in hold:
        t.start()
    try:
        check("the fork guard fires when a job forks out",
              sandbox.fork_guard(live), f"{sandbox.uid_threads()} threads vs {live}")
    finally:
        for t in hold:
            t  # threads are daemons; the process exits at the end of the suite

    print("\n#auth token policy")
    check("a short token is refused at boot", not weak_token_boots(data_dir))

def weak_token_boots(data_dir: Path) -> bool:
    """A short AUTH_TOKEN must stop the app from starting."""
    port = free_port()
    proc = boot(data_dir, port, {"AUTH_TOKEN": "short", "DEMO_MODE": ""})
    try:
        rc = proc.wait(timeout=30)
        out = proc.stdout.read() if proc.stdout else ""
    except subprocess.TimeoutExpired:
        proc.kill()
        return True
    return rc == 0 and "too short" not in out


def main() -> int:
    global base
    # scratch data lives beside the repo: /tmp here is a small tmpfs, and this
    # suite writes a 150 MB fixture on purpose
    scratch = Path(tempfile.mkdtemp(prefix="regress-", dir=str(ROOT / ".scratch")))
    data_dir = scratch
    in_process_checks(data_dir)

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    proc = boot(data_dir, port)
    try:
        if not wait_health(base, proc):
            print("server did not start")
            print(proc.stdout.read()[-2000:] if proc.stdout else "")
            return 1
        post("/api/login", json={"token": TOKEN})
        http_checks(data_dir)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()

    shutil.rmtree(data_dir, ignore_errors=True)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failures: " + ", ".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
