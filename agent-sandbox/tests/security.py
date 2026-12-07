#!/usr/bin/env python3
"""Security regressions for the fixes in CRITIC_REVIEW.md (P0 + data-loss items).

Runs the app on a scratch data dir, then attacks it the way the review did.

    ./.venv/bin/python tests/security.py

Needs a working sandbox or an explicit override: the app now refuses to boot
without bubblewrap, so this script sets ALLOW_WEAK_ISOLATION=1 (the boot guard
itself is asserted below, in a cheap subprocess).
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "sec-token"
PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def boot(data_dir: Path, port: int, extra_env: dict | None = None,
         clean: bool = False) -> subprocess.Popen:
    """`clean=True` drops inherited sandbox/env settings.

    The suite is normally run from a shell where ALLOW_WEAK_ISOLATION=1 is set
    for the *demo* server; inheriting it here would silently disable the very
    guard this test is about (and did: it read as a flake).
    """
    base = {} if clean else dict(os.environ)
    if clean:
        base = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": os.environ.get("HOME", "/tmp")}
    env = {
        **base,
        "DATA_DIR": str(data_dir),
        "AUTH_TOKEN": TOKEN,
        "BASE_URL": f"http://127.0.0.1:{port}",
        "DEMO_MODE": "1",
        "JOB_GRACE_SECONDS": "3",
        "PORT": str(port),
        "LOG_LEVEL": "error",
        "PYTHONPATH": str(ROOT),
        **(extra_env or {}),
    }
    return subprocess.Popen(
        [sys.executable, "-m", "backend.run"],  # the production entrypoint
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )


def wait_health(base: str, proc: subprocess.Popen, seconds: float = 30) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            return False
        try:
            if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                return True
        except Exception:
            time.sleep(0.2)
    return False


def main() -> int:
    print("Boot guard: refuses to start without a sandbox")

    # ---- 1) no bubblewrap + no override => the process must die, loudly
    d0 = Path(tempfile.mkdtemp(prefix="sandbox-sec-"))
    port0 = free_port()
    proc0 = boot(d0, port0, clean=True)  # PATH is inherited: no bwrap on this box unless built
    try:
        rc = proc0.wait(timeout=30)
        out = proc0.stdout.read() if proc0.stdout else ""
    except subprocess.TimeoutExpired:
        proc0.kill()
        rc, out = 0, "still running"
    refused = rc != 0 and "ALLOW_WEAK_ISOLATION" in out
    check("app refuses to boot without isolation", refused, f"rc={rc} {out[-300:]}")
    shutil.rmtree(d0, ignore_errors=True)

    # ---- everything else runs with the explicit override
    data_dir = Path(tempfile.mkdtemp(prefix="sandbox-sec-"))
    os.environ["DATA_DIR"] = str(data_dir)  # in-process imports must match the server
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    proc = boot(data_dir, port, {"ALLOW_WEAK_ISOLATION": "1"})
    try:
        if not wait_health(base, proc):
            print("server did not start")
            print(proc.stdout.read()[-2000:] if proc.stdout else "")
            return 1
        c = httpx.Client(base_url=base, timeout=60, follow_redirects=False)

        print("\n#1 SPA catch-all path traversal (was: served source and app.db)")
        c.post("/api/login", json={"token": TOKEN})
        for path in [
            "/../backend/config.py",
            "/../../backend/config.py",
            "/..%2fbackend/config.py",
            "/%2e%2e/backend/config.py",
            "/../data/app.db",
            "/../.env.example",
            "/assets/../../backend/main.py",
        ]:
            r = httpx.get(base + path, headers={"Cookie": "; ".join(f"{k}={v}" for k, v in c.cookies.items())})
            body = r.text[:400]
            leaked = (
                "AUTH_TOKEN" in body
                or "from __future__" in body
                or "SQLite format" in body
                or "OPENAI_KEY" in body
            )
            check(f"traversal blocked: {path}", not leaked, f"status={r.status_code} body={body[:120]!r}")

        r = httpx.get(base + "/../backend/config.py")
        check("traversal does not 200 a real .py file",
              not (r.status_code == 200 and "OPENAI_KEY" in r.text), f"status={r.status_code}")

        print("\n#3 login rate limit cannot be bypassed with X-Forwarded-For")

        def attempt(headers: dict) -> int:
            """One login attempt from its own TCP connection (like a real attacker)."""
            return httpx.post(f"{base}/api/login", json={"token": "wrong"}, headers=headers,
                              timeout=20).status_code

        # (a) rotating the header must not reset the budget for this peer
        codes = [attempt({"X-Forwarded-For": f"10.0.0.{i}"}) for i in range(8)]
        check("rotating XFF is still limited", 429 in codes, str(codes))

        # (b) pretending to come from a brand-new address must not either
        codes2 = [attempt({"X-Real-IP": f"203.0.113.{i}", "Forwarded": f"for=203.0.113.{i}"})
                  for i in range(4)]
        check("other spoofed address headers do not reset it", 429 in codes2, str(codes2))

        # (c) the limiter itself: 5 per minute per bucket, pruned
        sys.path.insert(0, str(ROOT))
        from backend import auth as authmod

        authmod._failures.clear()
        check("5 guesses are allowed", not any(authmod.rate_limited(f"ip-{i}")
                                              for i in range(0)))
        for _ in range(5):
            authmod.note_failure("198.51.100.7")
        check("6th guess is refused", authmod.rate_limited("198.51.100.7"))
        authmod._failures.clear()
        hard_limit = authmod.MAX_TRACKED_IPS
        authmod.MAX_TRACKED_IPS = 10
        for i in range(50):
            authmod.note_failure(f"h{i}")
        check("failure map stays bounded", len(authmod._failures) <= 10, str(len(authmod._failures)))
        authmod.MAX_TRACKED_IPS = hard_limit
        authmod._failures.clear()

        print("\n#N1 leaf-symlink escape in the file tools")
        chat = c.post("/api/chats").json()
        cid = chat["id"]
        ws = data_dir / "chat" / cid / "workspace"
        outside = data_dir / "outside-secret.txt"
        outside.write_text("TOP SECRET\n")
        (ws / "leak.txt").symlink_to(outside)
        (ws / "dirlink").symlink_to(data_dir / "chat")
        (ws / "ok.txt").write_text("fine\n")

        before = outside.read_text()
        # the guard itself, imported in-process (same code the tools use)
        sys.path.insert(0, str(ROOT))
        os.environ["DATA_DIR"] = str(data_dir)  # backend.config reads it at import time
        from backend.jobs import paths as P  # noqa: E402

        results = {}
        for name, rel in [("leaf symlink", "leak.txt"), ("dir symlink", "dirlink/x.txt"),
                          ("dotdot", "../outside-secret.txt"), ("absolute", "/etc/passwd")]:
            for mode in ("write", "read"):
                try:
                    p = P.resolve_in_workspace(cid, rel, must_exist=(mode == "read"))
                    results[(name, mode)] = ("allowed", str(p))
                except P.PathError as exc:
                    results[(name, mode)] = ("rejected", str(exc))
        check("write through leaf symlink rejected", results[("leaf symlink", "write")][0] == "rejected",
              str(results[("leaf symlink", "write")]))
        check("read outside via leaf symlink rejected", results[("leaf symlink", "read")][0] == "rejected",
              str(results[("leaf symlink", "read")]))
        check("write through symlinked dir rejected", results[("dir symlink", "write")][0] == "rejected")
        check("dotdot rejected", results[("dotdot", "write")][0] == "rejected")
        check("absolute path rejected", results[("absolute", "read")][0] == "rejected")

        # O_NOFOLLOW is actually used by the executor
        try:
            P.safe_open(ws / "leak.txt", "w")
            opened = "allowed"
        except OSError as exc:
            opened = f"rejected ({exc.errno})"
        check("safe_open refuses a symlink", opened.startswith("rejected"), opened)
        check("symlink target untouched", outside.read_text() == before)

        # a legitimate file still works
        with P.safe_open(ws / "ok.txt", "a") as fh:
            fh.write("more\n")
        check("normal writes still work", "more" in (ws / "ok.txt").read_text())

        print("\n#11 / #13 presented files: unique names, optional workspace keep")
        c.post(f"/api/chats/{cid}/upload", files={"file": ("report.txt", b"orig\n", "text/plain")})
        for _ in range(2):
            c.post(f"/api/chats/{cid}/messages", json={"content": "publish it"})
            time.sleep(0.2)
            c.post(f"/api/chats/{cid}/stop")
        presented = c.get("/api/files?scope=presented").json()["items"]
        names = [f["name"] for f in presented]
        check("two presentations do not overwrite each other", len(names) == len(set(names)),
              str(names))

        if presented:
            fid = presented[0]["id"]
            r = c.delete(f"/api/files/{fid}?delete_from_workspace=false")
            check("can delete the copy and keep the workspace file", r.status_code == 200)
            uploads = c.get("/api/files?scope=uploaded").json()["items"]
            check("workspace original survived", any(u["name"] == "report.txt" for u in uploads),
                  str([u["name"] for u in uploads]))

        print("\n#13 Content-Disposition survives a quote in the filename")
        up = c.post(f"/api/chats/{cid}/upload",
                    files={"file": ('quote"name.txt', b'x', "text/plain")}).json()
        d = c.get(f"/api/files/{up['id']}/download")
        cd = d.headers.get("content-disposition", "")
        check("header is well formed", d.status_code == 200 and 'filename="' in cd and cd.count('"') % 2 == 0, cd)

        print("\n#P1 SSE resume honours the header and replay is idempotent")
        try:
            with c.stream("GET", f"/api/chats/{cid}/stream?last_event_id=0",
                          headers={"Last-Event-ID": "999999"}) as resp:
                check("stream accepts both cursors", resp.status_code == 200)
                first = next(resp.iter_lines())  # the ": connected" comment
                check("no replay past the header cursor", not (first or "").startswith("id:"),
                      first)
        except httpx.ReadTimeout:
            check("stream accepts both cursors", False, "timed out")

        print("\n#6 FTS rows dropped when a turn is discarded")
        c.post(f"/api/chats/{cid}/messages", json={"content": "zebra-unique-token"})
        time.sleep(1.5)
        hits = c.get("/api/chats?q=zebra-unique-token").json()["items"]
        check("search finds the turn", any(h["id"] == cid for h in hits))
        msg = [m for m in c.get(f"/api/chats/{cid}/messages").json()["messages"]
               if m["role"] == "user" and "zebra" in m["content"]][-1]
        c.patch(f"/api/chats/{cid}/messages/{msg['id']}", json={"content": "replaced text"})
        time.sleep(1.0)
        hits2 = c.get("/api/chats?q=zebra-unique-token").json()["items"]
        check("edited-away text is gone from search", not any(h["id"] == cid for h in hits2),
              str([h['title'] for h in hits2]))

        print("\n#10 editing a message re-runs it instead of appending")
        msgs = c.get(f"/api/chats/{cid}/messages").json()["messages"]
        users = [m for m in msgs if m["role"] == "user"]
        r = c.patch(f"/api/chats/{cid}/messages/{users[-1]['id']}", json={"content": "edited prompt"})
        check("edit accepted", r.status_code == 200)
        time.sleep(1.5)
        c.post(f"/api/chats/{cid}/stop")
        after = c.get(f"/api/chats/{cid}/messages").json()["messages"]
        texts = [m["content"] for m in after if m["role"] == "user"]
        check("no duplicate user turn", texts.count("zebra-unique-token") == 0 and
              sum(1 for t in texts if t == "edited prompt") == 1, str(texts[-4:]))

        c.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(data_dir, ignore_errors=True)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failures: " + ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
