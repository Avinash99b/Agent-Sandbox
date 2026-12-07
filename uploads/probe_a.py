"""In-process probes against the real backend modules (temp DATA_DIR)."""
import asyncio, json, os, sys, tempfile, time
from pathlib import Path

REPO = sys.argv[1]
tmp = tempfile.mkdtemp(prefix="probe-a-")
os.environ.update(DATA_DIR=tmp, AUTH_TOKEN="t", DEMO_MODE="1", ALLOW_WEAK_ISOLATION="1")
sys.path.insert(0, REPO)

from backend.db import init_db, get_conn, new_id          # noqa: E402
from backend.jobs.paths import ensure_chat_dirs, workspace_dir  # noqa: E402
from backend.jobs.manager import jobs                       # noqa: E402
from backend.jobs import executors                          # noqa: E402
from backend.files_util import register_file, chat_disk_usage, sync_workspace_files  # noqa: E402
from backend.agent import loop                              # noqa: E402
from backend.routes import files as files_routes            # noqa: E402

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


async def main():
    jobs.bind(executors.run_job)

    # ---------- P1: read_file on ordinary text files
    cid = mkchat()
    ws = workspace_dir(cid)
    (ws / "notes.txt").write_text("hello\nworld\n")
    (ws / "script.py").write_text("print('x')\n")
    (ws / "data.json").write_text('{"a":1}\n')
    (ws / "README.rst").write_text("rst text\n")
    res = {}
    for name in ["notes.txt", "script.py", "data.json", "README.rst"]:
        job = jobs.create(cid, "read_file", {"path": name})
        await executors._read_file(job)
        res[name] = (Path(job["dir"]) / "stdout.log").read_text().strip().replace("\n", " | ")
    out("P1 read_file on text files", *[f"{k:12} -> {v}" for k, v in res.items()])

    # ---------- P2: orphaned tool_calls after an interrupted turn
    cid2 = mkchat()
    loop.add_message(cid2, "user", "convert my file")
    loop.add_message(cid2, "assistant", "on it", {"tool_calls": [{"id": "call_1", "name": "exec_shell", "args": {"command": "sleep 100"}, "status": "running"}], "done": False})
    loop.add_message(cid2, "user", "actually, never mind, do X instead")
    msgs = loop.build_model_messages(cid2, [])
    seq = []
    for m in msgs:
        seq.append(m["role"] + ("(tool_calls)" if m.get("tool_calls") else ""))
    bad = False
    for i, m in enumerate(msgs):
        if m.get("tool_calls"):
            ids = {c["id"] for c in m["tool_calls"]}
            following = {x.get("tool_call_id") for x in msgs[i+1:i+1+len(ids)] if x["role"] == "tool"}
            bad = bad or not ids <= following
    out("P2 payload after interrupting a turn mid-tool-call", "roles sent to model: " + " -> ".join(seq),
        f"assistant tool_calls without matching tool reply (OpenAI rejects with 400): {bad}")

    # ---------- P3: long tool loop drops the user's request out of the window
    cid3 = mkchat()
    loop.add_message(cid3, "user", "THE ORIGINAL TASK")
    for i in range(35):  # 35 iterations: assistant + tool each
        loop.add_message(cid3, "assistant", "", {"tool_calls": [{"id": f"c{i}", "name": "exec_shell", "args": {}}]})
        loop.add_message(cid3, "tool", "{}", {"tool_call_id": f"c{i}"})
    msgs = loop.build_model_messages(cid3, [])
    has_user = any(m["role"] == "user" for m in msgs)
    out("P3 history window after 35 tool iterations (70 rows, limit=60)", f"user task still in prompt: {has_user}", f"messages sent: {len(msgs)}")

    # ---------- P5: duplicates in 'All', delete-presented default behaviour
    cid5 = mkchat()
    ws5 = workspace_dir(cid5)
    (ws5 / "report.txt").write_text("my original upload\n")
    register_file(cid5, "uploaded", ws5 / "report.txt", name="report.txt")
    job = jobs.create(cid5, "present_file", {"path": "report.txt"})
    await executors._present_file(job)
    (ws5 / "made_by_agent.csv").write_text("a,b\n1,2\n")
    sync_workspace_files(cid5)
    (ws5 / "made_by_agent.csv")  # then presented:
    job = jobs.create(cid5, "present_file", {"path": "made_by_agent.csv"})
    await executors._present_file(job)
    listing = await files_routes.list_files(scope="all", q="", sort="name", cursor=0, limit=100, sync=False)
    names = [(i["name"], i["kind"]) for i in listing["items"] if i["chat_id"] == cid5]
    out("P5a /api/files scope=all (one upload + one agent file, each presented once)", *[str(n) for n in names],
        f"-> {len(names)} rows for 2 logical deliverables")
    pres = [i for i in listing["items"] if i["chat_id"] == cid5 and i["kind"] == "presented" and i["name"] == "report.txt"][0]
    r = await files_routes.delete_file(pres["id"])  # default query value delete_from_workspace=True
    still = (ws5 / "report.txt").exists()
    ghost = [i for i in (await files_routes.list_files(scope="uploaded", q="", sort="name", cursor=0, limit=100, sync=False))["items"] if i["chat_id"] == cid5]
    out("P5b delete presented copy with API default", f"response={r}", f"user's original upload still on disk: {still}",
        f"uploaded row left behind: {[(g['name'], g['missing']) for g in ghost]}")

    # ---------- P6: disk usage cache invalidation
    cid6 = mkchat()
    a = chat_disk_usage(cid6)
    sub = workspace_dir(cid6) / "deep"; sub.mkdir()
    (sub / "big.bin").write_bytes(b"0" * 5_000_000)
    time.sleep(0.05)
    b = chat_disk_usage(cid6)
    (sub / "big2.bin").write_bytes(b"0" * 5_000_000)
    c = chat_disk_usage(cid6)
    out("P6 chat_disk_usage after writing 10 MB into workspace/deep/", f"before={a} after_5MB={b} after_10MB={c}  (true size 10,000,000)")

    # ---------- P10: sync rewrites created_at for unchanged files
    cid10 = mkchat()
    ws10 = workspace_dir(cid10)
    (ws10 / "old.txt").write_text("x")
    os.utime(ws10 / "old.txt", (1_600_000_000, 1_600_000_000))
    sync_workspace_files(cid10)
    t1 = get_conn().execute("SELECT created_at FROM files WHERE chat_id=?", (cid10,)).fetchone()[0]
    time.sleep(1.1)
    sync_workspace_files(cid10)
    t2 = get_conn().execute("SELECT created_at FROM files WHERE chat_id=?", (cid10,)).fetchone()[0]
    out("P10 file created_at across two syncs of an untouched file", f"first={t1:.1f} second={t2:.1f} moved_forward={t2 - t1:.1f}s (file mtime is 2020)")

    # ---------- P13: regenerate while a turn is running
    class SlowClient:
        async def stream_step(self, messages, on_delta):
            for i in range(200):
                await on_delta(f"w{i} ")
                await asyncio.sleep(0.05)
            return loop.StepResult()
    loop.make_client = lambda: SlowClient()
    cid13 = mkchat()
    loop.start_turn(cid13, "go", [])
    await asyncio.sleep(0.4)
    first = loop._turns[cid13]
    loop.regenerate(cid13)
    await asyncio.sleep(0.2)
    second = loop._turns[cid13]
    alive_first = not first.task.done()
    cancelled = loop.cancel_turn(cid13)          # what the Stop button does
    await asyncio.sleep(0.3)
    out("P13 POST /regenerate during a running turn",
        f"first turn still running after regenerate: {alive_first}",
        f"Stop cancelled only the newest turn; first task alive after Stop: {not first.task.done()}")
    first.task.cancel()

    # ---------- P4: Stop discards the streamed text
    loop.make_client = lambda: SlowClient()
    cid4 = mkchat()
    q, _ = loop.bus.subscribe(cid4, 0)
    loop.start_turn(cid4, "stream please", [])
    await asyncio.sleep(1.2)
    loop.cancel_turn(cid4)
    await asyncio.sleep(0.4)
    shown = ""
    while not q.empty():
        seq_, ev, data = q.get_nowait()
        if ev == "delta":
            shown += data["text"]
    row = get_conn().execute("SELECT content FROM messages WHERE chat_id=? AND role='assistant'", (cid4,)).fetchone()
    out("P4 Stop mid-stream", f"text the user watched stream in: {len(shown)} chars  ({shown[:40]!r}...)",
        f"text persisted to the DB: {len(row['content'])} chars ({row['content']!r})")


asyncio.run(main())
