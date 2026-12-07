#!/usr/bin/env python3
"""End-to-end smoke test: boots the app on a scratch data dir and exercises
auth, uploads, the agent turn, jobs, SSE, files, downloads and deletion.

    ./.venv/bin/python tests/smoke.py
"""

from __future__ import annotations

import json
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
TOKEN = "smoke-token"
PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main() -> int:
    data_dir = Path(tempfile.mkdtemp(prefix="sandbox-smoke-"))
    port = free_port()
    env = {
        **os.environ,
        "DATA_DIR": str(data_dir),
        "AUTH_TOKEN": TOKEN,
        "BASE_URL": f"http://127.0.0.1:{port}",
        "JOB_GRACE_SECONDS": "3",
        "MAX_CONCURRENT_JOBS": "2",
        "DEMO_MODE": "1",
        "PORT": str(port),
        "LOG_LEVEL": "error",
        "PYTHONPATH": str(ROOT),
    }
    env.setdefault("ALLOW_WEAK_ISOLATION", "1")  # no bwrap in this CI box
    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.run"],
        cwd=ROOT, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            print("server did not start")
            return 1

        c = httpx.Client(base_url=base, timeout=45)

        print("\nAuth")
        check("health is public", httpx.get(f"{base}/api/health").status_code == 200)
        check("api guarded", c.get("/api/chats").status_code == 401)
        check("bad token rejected", c.post("/api/login", json={"token": "nope"}).status_code == 401)
        r = c.post("/api/login", json={"token": TOKEN})
        check("login sets cookie", r.status_code == 200 and "auth" in c.cookies)
        check("/api/me works", c.get("/api/me").json()["ok"] is True)

        print("\nChats + upload")
        chat = c.post("/api/chats").json()
        cid = chat["id"]
        check("chat created", chat["title"] == "New chat")
        up = c.post(f"/api/chats/{cid}/upload",
                    files={"file": ("notes.txt", b"hello sandbox\n", "text/plain")})
        check("upload indexed", up.status_code == 200 and up.json()["kind"] == "uploaded")
        dup = c.post(f"/api/chats/{cid}/upload",
                     files={"file": ("notes.txt", b"second\n", "text/plain")})
        check("duplicate names de-duplicated", dup.json()["name"] == "notes (1).txt")

        print("\nAgent turn")
        send = c.post(f"/api/chats/{cid}/messages", json={"content": "inventory please"})
        check("turn accepted", send.status_code == 200 and "stream_id" in send.json())
        events: list[tuple[str, dict]] = []
        deadline = time.time() + 60
        with c.stream("GET", f"/api/chats/{cid}/stream?last_event_id=0", timeout=70) as resp:
            ev = ""
            for line in resp.iter_lines():
                if time.time() > deadline:
                    break
                if line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: "):
                    events.append((ev, json.loads(line[6:])))
                    if ev == "done":
                        break
        kinds = {e for e, _ in events}
        check("stream emits deltas", "delta" in kinds)
        check("stream emits tool calls", "tool_call" in kinds)
        check("stream emits tool results", "tool_result" in kinds)
        check("stream emits presented file", "file" in kinds)
        check("stream finishes", "done" in kinds)
        results = [d for e, d in events if e == "tool_result"]
        check("every tool call finished successfully",
              bool(results) and all(r.get("result", {}).get("status") == "done" for r in results),
              str([r.get("result", {}).get("status") for r in results]))
        check("title auto-generated",
              c.get(f"/api/chats/{cid}").json()["title"].lower().startswith("inventory"))

        print("\nMessages + jobs")
        msgs = c.get(f"/api/chats/{cid}/messages").json()
        roles = [m["role"] for m in msgs["messages"]]
        check("history has user/assistant/tool", {"user", "assistant", "tool"} <= set(roles))
        check("assistant message has tool cards",
              any(m["meta"].get("tool_calls") for m in msgs["messages"] if m["role"] == "assistant"))
        check("chat payload includes files", bool(msgs["files"]))
        job_id = results[0]["job_id"]
        job = c.get(f"/api/jobs/{job_id}").json()
        check("job has logs", "stdout" in job and job["status"] == "done")
        check("job list", len(c.get(f"/api/chats/{cid}/jobs").json()["items"]) >= 3)

        print("\nFiles")
        files = c.get("/api/files?scope=presented").json()
        check("presented file listed", files["total"] >= 1)
        fid = files["items"][0]["id"]
        dl = c.get(f"/api/files/{fid}/download")
        check("download works", dl.status_code == 200 and len(dl.content) > 0)
        check("download is an attachment",
              "attachment" in dl.headers.get("content-disposition", ""))
        check("nosniff set", dl.headers.get("x-content-type-options") == "nosniff")
        rng = c.get(f"/api/files/{fid}/download", headers={"Range": "bytes=0-9"})
        check("range supported", rng.status_code == 206 and len(rng.content) == 10)
        prev = c.get(f"/api/files/{fid}/preview")
        check("preview served inline", prev.status_code == 200 and "inline" in
              prev.headers.get("content-disposition", ""))
        all_files = c.get("/api/files?scope=workspace").json()["items"]
        check("workspace indexed", bool(all_files), str([f["name"] for f in all_files]))
        dedup = c.get("/api/files").json()["items"]
        # the honest assertion: de-dup must collapse *logical* files, not ids
        # (ids are always unique, so comparing them proved nothing)
        keys = [(f["chat_id"], f["name"]) for f in dedup]
        check("no duplicate files in All (by chat + name)", len(set(keys)) == len(keys),
              str(keys))

        print("\nSearch + rename")
        check("fts finds the chat", any(ch["id"] == cid for ch in
                                       c.get("/api/chats?q=inventory").json()["items"]))
        check("rename", c.patch(f"/api/chats/{cid}", json={"title": "Renamed"}).json()["title"] == "Renamed")

        print("\nStop / regenerate")
        c.post(f"/api/chats/{cid}/messages", json={"content": "again please"})
        time.sleep(0.4)
        check("stop accepted", c.post(f"/api/chats/{cid}/stop").status_code == 200)
        time.sleep(1.2)
        reg = c.post(f"/api/chats/{cid}/regenerate")
        check("regenerate accepted", reg.status_code == 200)
        time.sleep(2.0)
        c.post(f"/api/chats/{cid}/stop")

        print("\nDelete")
        check("file delete", c.delete(f"/api/files/{fid}").json()["ok"] is True)
        check("chat delete", c.delete(f"/api/chats/{cid}").json()["ok"] is True)
        check("chat gone", c.get(f"/api/chats/{cid}").status_code == 404)
        left = [f for f in c.get("/api/files").json()["items"] if f["chat_id"] == cid]
        check("files gone with chat", not left, str([f["name"] for f in left]))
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
