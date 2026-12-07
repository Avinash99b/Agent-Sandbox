"""Second probe set: TOCTOU on file tools, retry duplication, auth limiter, preview memory."""
import asyncio, json, os, resource, subprocess, sys, tempfile, time
from pathlib import Path

REPO = sys.argv[1]
tmp = tempfile.mkdtemp(prefix="probe-b-")
os.environ.update(DATA_DIR=tmp, AUTH_TOKEN="correct-horse-battery", DEMO_MODE="1", ALLOW_WEAK_ISOLATION="1")
sys.path.insert(0, REPO)

import httpx                                                    # noqa: E402
from backend.db import init_db, get_conn, new_id                # noqa: E402
from backend.jobs.paths import ensure_chat_dirs, workspace_dir  # noqa: E402
from backend.jobs.manager import jobs                           # noqa: E402
from backend.jobs import executors                              # noqa: E402
from backend.files_util import register_file                    # noqa: E402
from backend.agent import loop                                  # noqa: E402
from backend.routes import files as files_routes                # noqa: E402

init_db()


def mkchat():
    cid = new_id("chat"); now = time.time()
    get_conn().execute("INSERT INTO chats(id,title,created_at,updated_at) VALUES (?,?,?,?)", (cid, "t", now, now))
    ensure_chat_dirs(cid)
    return cid


def out(title, *lines):
    print(f"\n### {title}")
    for l in lines:
        print("   ", l)


async def toctou():
    """Real executors._write (the app-process write_file tool) vs a sandboxed-shell-style flipper."""
    cid = mkchat()
    ws = workspace_dir(cid)
    victim = Path(tmp) / "VICTIM_outside_workspace"
    victim.mkdir()
    (ws / "d").mkdir()
    # what a background `exec_shell` job could run inside the sandbox (symlink target is just a string)
    flipper = subprocess.Popen(
        ["bash", "-c", f'cd "{ws}"; while :; do rm -rf d; ln -s "{victim}" d; rm -f d; mkdir d; done'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    jobs.bind(executors.run_job)
    t0 = time.time(); attempts = 0; refused = 0
    try:
        while time.time() - t0 < 25 and not list(victim.iterdir()):
            attempts += 1
            job = jobs.create(cid, "write_file", {"path": f"d/f{attempts}.txt", "content": "WRITTEN BY APP PROCESS OUTSIDE THE WORKSPACE"})
            await executors._write(job, append=False)
            if jobs.get(job["id"])["status"] == "failed":
                refused += 1
    finally:
        flipper.kill()
    hits = list(victim.iterdir())
    out("TOCTOU: write_file tool vs symlink-swapping background job",
        f"attempts={attempts} refused={refused} elapsed={time.time()-t0:.1f}s",
        f"files that landed OUTSIDE the chat workspace: {[h.name for h in hits][:3]} ({len(hits)})")


async def retry_dup():
    """Mid-stream connection drop -> retry -> is text duplicated?"""
    sse = lambda t: ('data: ' + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n\n").encode()
    calls = {"n": 0}

    async def handle(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        # drain body (content-length)
        calls["n"] += 1
        head = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
        writer.write(head)
        def chunk(b): return hex(len(b))[2:].encode() + b"\r\n" + b + b"\r\n"
        if calls["n"] == 1:
            writer.write(chunk(sse("Hello ")) + chunk(sse("wor")))
            await writer.drain(); await asyncio.sleep(0.2)
            writer.transport.abort()                 # connection reset mid-stream
            return
        writer.write(chunk(sse("Hello ")) + chunk(sse("world!")) + chunk(b"data: [DONE]\n\n") + b"0\r\n\r\n")
        await writer.drain(); writer.close()

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    client = loop.OpenAIClient(); client.key = "k"; client.base = f"http://127.0.0.1:{port}"; client.RETRIES = 3
    loop.asyncio.sleep  # (backoff is 1.5s)
    seen = []
    async def on_delta(t): seen.append(t)
    res = await client.stream_step([{"role": "user", "content": "hi"}], on_delta)
    srv.close()
    out("Mid-stream drop + retry (OpenAIClient.stream_step)",
        f"deltas pushed to the UI: {''.join(seen)!r}", f"final step.content: {res.content!r}",
        "docstring says: a retry only happens when nothing has been streamed yet")


async def auth_limits():
    from backend.main import app
    tr = httpx.ASGITransport(app=app)       # every request looks like one client, as behind a reverse proxy
    async with httpx.AsyncClient(transport=tr, base_url="http://x") as c:
        codes = []
        for i in range(60):
            r = await c.get("/api/me", headers={"Authorization": f"Bearer guess-{i}"})
            codes.append(r.status_code)
        out("Token guessing on a non-login endpoint (Bearer on GET /api/me)",
            f"60 wrong tokens -> statuses {sorted(set(codes))}; 429 count = {codes.count(429)}")
        # shared bucket: 'attacker' burns the login limit, then the owner (same proxy IP) logs in with the right token
        for i in range(6):
            await c.post("/api/login", json={"token": f"bad{i}"})
        r = await c.post("/api/login", json={"token": os.environ["AUTH_TOKEN"]})
        out("Owner logs in with the CORRECT token after 5 bad logins from anyone behind the same proxy IP",
            f"status={r.status_code} body={r.text}")


async def preview_mem():
    cid = mkchat()
    ws = workspace_dir(cid)
    p = ws / "huge.log"
    with open(p, "wb") as fh:
        fh.truncate(150 * 1024 * 1024)          # sparse 150 MB
    rec = register_file(cid, "workspace", p, name="huge.log")
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    t0 = time.time()
    resp = await files_routes.preview(rec["id"])
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    out("GET /api/files/{id}/preview on a 150 MB .log (budget: 512 MB total, app ~100 MB)",
        f"peak RSS {before} MB -> {after} MB (+{after-before} MB), event loop blocked ~{time.time()-t0:.2f}s, body returned={len(resp.body)} bytes")


async def main():
    only = sys.argv[2] if len(sys.argv) > 2 else "all"
    if only in ("all", "retry"): await retry_dup()
    if only in ("all", "auth"): await auth_limits()
    if only in ("all", "preview"): await preview_mem()
    if only in ("all", "toctou"): await toctou()

asyncio.run(main())
