# Critic Review, Round 2 — Agent-Sandbox

**Reviewed:** 2026-12-07 · **Scope:** the repo as shipped in the archive, i.e. *after* `docs/REVIEW-RESPONSE.md`.
**Method:** read every backend module, the main frontend pages, tests, Dockerfile/compose; ran `tests/smoke.py` and `tests/security.py`; then wrote probes (`probe_a.py`, `probe_b.py`, `probe_ui.py`, delivered alongside this file) that import the real modules, or drive the real UI in Chromium, to confirm each suspicion.

Evidence tags: **[Reproduced]** I ran it and saw the failure · **[Code]** read from the code, not executed · **[Not runnable]** needs bubblewrap, which this box does not have.

## Verdict

The Round-1 fixes are real where they were simple (path traversal, boot guard, XFF spoofing, unique present names, ensureChat, sidebar cursor). Both suites pass exactly as claimed (**37/37, 30/30** reproduced). But the response doc over-reports in several places, and the most important bugs are in code the tests never touch: the agent loop under interruption, `read_file`, and the file tools' relationship to the sandbox.

Biggest items:

1. **The app-process file tools can be raced out of the workspace** (P0). A background shell job plus a concurrent `write_file` landed a file outside the workspace in ~2 s. That is a sandbox escape to arbitrary write (and, by the same pattern, read).
2. **`read_file` calls every `.txt/.py/.json/.md/.csv…` file "binary"** (P1). The model cannot read text files with its own read tool.
3. **Interrupting a turn mid-tool-call bricks the chat** (P1): the next model request carries an assistant `tool_calls` with no tool replies, which OpenAI-compatible endpoints reject.
4. **"Edit message" 404s on every message after the first** in a session (P1), though Round 1 marked it fixed.
5. The login limiter is bypassed by guessing on any other endpoint, and (behind a proxy) lets anyone lock the owner out (P1).

## Round-1 response: claim vs. reality

| # | Response says | I found |
|---|---|---|
| 1 SPA traversal | Fixed | **Confirmed fixed** (7 probes pass; code bounds via `resolve()`+`is_relative_to`). |
| 2 Weak isolation | Boot guard | **Confirmed**. See N8 for what the guard still doesn't cover. |
| 3 XFF bypass | Fixed | **Partly.** Spoofing is closed on `/api/login`, but see N7 (guessing elsewhere is unlimited; shared-bucket lockout; `TRUST_PROXY_HEADERS=1` trusts `*`). |
| 4 `--size` order | Fixed, real-argv probe | Code is right and the probe now uses the real argv. **[Not runnable]**: no test ever runs the bwrap path (all suites set `ALLOW_WEAK_ISOLATION=1`). |
| 5 SSE resume | Fixed | Fine in the normal case. **Regresses across a server restart** (N11). |
| 7 FTS rank | Fixed with `MIN(rank)` | Moot: `list_chats` re-sorts the ids by `updated_at` (`routes/chats.py:55`), so ranking is discarded. |
| 10 Edit last message | Fixed | **[Reproduced] Broken for any message after the first in a session** (N4). |
| 11 Delete presented → upload | Fixed | **Half.** UI now warns and offers "Keep workspace copy", but the API default and the red "Delete file" button still destroy the user's original, and leave a ghost `uploaded` row flagged `missing` **[Reproduced]**. |
| 12 "All" dedup | "No duplicate seen… verified against a live server" | **[Reproduced] Wrong.** One upload + one agent file, each presented once → **4 rows**. Every deliverable shows twice in "All". |
| 14 History truncation | "On turn boundaries; dangling results filtered" | **Wrong on both counts** (N3, N5). `history()` is a plain last-60-rows cut; only leading *tool* rows are dropped. Dangling *calls* are not handled at all. |
| 15 Orphan uploads (rejected) | "Writes to a temp name, `os.replace`s after the size check" | The code does **not** do that: it streams straight into a pre-reserved destination (`chats.py:268-285`). The *outcome* is probably fine (Starlette spools the multipart body before the handler runs, so a disconnect never reaches this code), but the stated justification is false, and the size cap is enforced only after the whole body is already on disk. |
| 18 Blocking I/O | Fixed | **Three executors only.** Tree walks, `sync_workspace_files`, `/preview` and `proc.wait(5)` still run on the loop (N12/N13). |
| 19 Files cache | "Mitigated, mtime-cached" | **[Reproduced] The cache never invalidates** (N14). |
| 23 Stale `idle` race | "Turn id compared; per-chat manager lock" | Neither exists: `status` events carry no turn id (`loop.py:340,424`, `Chat.tsx:167`) and there is no lock. Ordering is held together by a `sleep(0.15)` in two routes, and `/regenerate` has none (N6). |
| 25 unique_name race | `create_exclusive` | **Confirmed**, good fix. |

---

## P0

### N1. File tools run unsandboxed and are raceable → write/read outside the workspace  **[Reproduced]**
`backend/jobs/paths.py:112-166`, `backend/jobs/executors.py:154-245`

`write_file`, `append_file`, `read_file` and `present_file` execute **inside the app process** (full access to `/data`, `/app`, env). They validate with `realpath`, return, and *later* open by path. `O_NOFOLLOW` protects only the final component; an intermediate directory swapped for a symlink between check and open is followed. `read_file` and `present_file` check `is_symlink()` and then follow the leaf anyway (`copyfile`/`read_text`), so a leaf swap works too.

The attacker is the model (prompt injection via any uploaded or searched content is enough) running two things in one step: a background `exec_shell` that loops `rm -rf d; ln -s /app/backend d; rm -f d; mkdir d` (the symlink target is just a string, valid inside bubblewrap even though `/app` isn't mounted there), and `write_file d/main.py`.

Reproduction (`probe_b.py toctou`, uses the real `executors._write`): **2,108 attempts, 147 correctly refused, the 2,108th wrote outside the chat workspace**, all inside 2 seconds.

Impact: the Dockerfile `chown -R agent:agent /app /data`, so the app user can overwrite `/app/backend/*.py` → code execution outside the sandbox at next start (an OOM kill, which the agent can induce, triggers `restart: unless-stopped`), or corrupt `/data/app.db`. The read variant (not PoC'd, **[Code]**) can pull `/proc/self/environ` (`OPENAI_KEY`, `AUTH_TOKEN`) into the model's context, from where `curl` in the sandbox exfiltrates it (network defaults on).

**Fix, in order of strength:** (a) run the file tools *inside* the same bwrap as shell jobs (a tiny `python -c` helper), so there is one trust boundary; or (b) walk the path with `os.open(..., O_DIRECTORY|O_NOFOLLOW)` per component from a workspace dir-fd (or `openat2` with `RESOLVE_BENEATH|RESOLVE_NO_SYMLINKS`) and do all I/O through that fd; plus (c) make `/app` root-owned read-only and keep only `/data` writable by the runtime user. Add this probe as a regression test.

---

## P1

### N2. `read_file` treats text as binary  **[Reproduced]** — `executors.py:135-136`
The `binary` expression ORs in `path.suffix in {".log", ".py", ".md", ".csv", ".txt", ".json", …}` — the list that should mean *not* binary.
`notes.txt`, `script.py`, `data.json` → `[binary file] … bytes`; only `README.rst` (not in the list) was read. The demo agent never calls `read_file`, so no test covers it.
**Fix:** invert to `not in`, and sniff NULs for everything instead of trusting suffixes. Add a test.

### N3. Interrupted turn leaves unmatched `tool_calls` → every later request is a 400  **[Reproduced]** — `loop.py:225-260, 396`
`run_tool_calls` persists tool rows only *after* the jobs finish. Press **Stop**, send a new message while a tool runs (the `/messages` route cancels the turn), or restart the server mid-turn, and the DB holds `assistant{tool_calls:[call_1]}` with no `tool` row. `build_model_messages` filters orphaned *results* but not orphaned *calls*; probe shows `system → user → assistant(tool_calls) → user`. OpenAI-compatible APIs reject that, the chat shows "The model endpoint failed. Check OPENAI_BASE…" (misleading), and the chat stays broken until the user regenerates.
**Fix:** when building the prompt, for each assistant `tool_calls` id lacking a reply, synthesise `{"role":"tool","content":"{\"status\":\"interrupted\"}"}` (or drop the calls). Also write interrupted results on cancel.

### N4. "Edit message" returns 404 on any message after the first  **[Reproduced, Chromium]** — `Chat.tsx:395-408`
`send()` inserts an optimistic user message with id `tmp_<ts>` and never swaps in the id the server returns. A first message in a new chat is masked because the route change reloads history; every later message keeps `tmp_…` until reload. Probe: second message → edit → `PATCH …/messages/tmp_1796643850318 → 404 "no such message"`. `tests/ui.py` only edits the first message.
**Fix:** use `user_message.id` from the POST response (the PATCH route already returns it for edits; `send_message` returns `info["user_message"]`).

### N5. Long tool loops lose the user's request  **[Reproduced]** — `loop.py:210-222`
`history(limit=60)` is rows, not turns. After 35 tool iterations (70 rows) the prompt contains **no user message**; the agent forgets what it was asked. Defaults allow 40 iterations. There is also no token budget: 60 rows × up to 16 KB stdout + stderr can exceed a model's context, after which the chat 400s permanently (and the error text blames config). 
**Fix:** always pin the first user message of the current turn; window by turns and by estimated tokens; summarise or elide old tool output.

### N6. `POST /regenerate` during a running turn starts a second concurrent turn  **[Reproduced]** — `loop.py:478-506`, `chats.py:247`
Unlike `/messages` and the edit route, `regenerate` never cancels the active turn and overwrites `_turns[chat_id]`, so the first task keeps writing messages and **Stop only reaches the new one** (probe: the first task is still alive after Stop). The UI disables the button while busy, but the API doesn't. Same hole: edit and regenerate don't kill the discarded turn's background jobs.
**Fix:** one `async with chat_lock[chat_id]` around cancel→mutate→start, and have `regenerate` call the same cancel path.

### N7. Auth limiter: guessing is free elsewhere, and the owner can be locked out  **[Reproduced]** — `auth.py`, `routes/auth_routes.py`, `run.py:28`
- **Unlimited guessing.** The limiter exists only on `POST /api/login`. 60 wrong `Authorization: Bearer` values against `GET /api/me` → 60×`401`, **0×`429`**. The token is a single shared secret and `config.py` enforces no minimum length (`.env.example` ships `change-me-to-a-long-random-string`). With the sandbox able to reach `127.0.0.1:8000` (N8), the agent itself can brute-force it locally.
- **Lockout.** Without `TRUST_PROXY_HEADERS` (the compose default), everything behind a reverse proxy is one bucket (the proxy IP). Five bad logins from anyone → the owner's **correct** token gets `429`. Reproduced.
- **`TRUST_PROXY_HEADERS=1` ⇒ `forwarded_allow_ips="*"`** (`run.py:28`). Compose publishes `8000:8000`; anyone who reaches the port directly can spoof the leftmost XFF again. It should be the proxy's address/CIDR, not `*`.
- Cookie is the raw master token (no server-side session, no revocation except changing env + restart).
**Fix:** count failures in `require_auth`, not only `/login`; require ≥32 chars (or refuse the placeholder) at boot; trust a configured CIDR; consider rotating session ids.

### N8. Sandbox hardening gaps around bubblewrap  **[Code; not runnable here]**
- `popen()` applies rlimits only when `not plan.isolated` (`sandbox.py:226`): the **strong** mode has **no** `RLIMIT_FSIZE/NPROC/CPU/AS`, no disk quota (workspace is an unbounded rw bind on the same volume as SQLite), and compose sets no `pids_limit`. `yes > big` or a fork bomb takes the app down. The 2 s watchdog polls RSS only.
- Compose uses `seccomp=unconfined` for the **whole** container (no custom profile, no `cap_drop`, no `no-new-privileges`, no read-only rootfs); bubblewrap adds no seccomp filter itself.
- `ALLOW_SANDBOX_NETWORK=true` is `--share-net` to the container's own namespace: jobs can reach `127.0.0.1:8000`, link-local metadata (`169.254.169.254`) and anything on the private network (SSRF by design).
- The boot guard only proves bwrap *starts*; no test in either suite runs the bwrap argv.
**Fix:** apply the rlimits in both modes (via `prlimit`/`ulimit` in the wrapper), enforce a per-chat disk quota, add `pids_limit`, a tailored seccomp profile, and default the network to a filtered egress.

### N9. Mid-stream retry duplicates text  **[Reproduced]** — `loop.py:156-158, 91-103`
The docstring says a retry only happens when nothing has been streamed. The code retries on *any* `httpx.HTTPError`, including mid-stream, while `on_delta` has already pushed tokens. Probe: server drops after `Hello wor`, retry streams `Hello world!`; the browser received **`Hello worHello world!`** (and, on the no-tool path, no `message_final` corrects it until reload).
**Fix:** track `emitted`; retry only before the first delta, or send a `reset` event that clears the bubble.

### N10. Stop throws away what was streamed  **[Reproduced]** — `loop.py:348-361`
`on_delta` clears `buffer` after every flush; the cancel path saves `"".join(buffer)`. Probe: **82 characters watched, 4 persisted** (`'w23 '`). After reload the partial answer is gone. Keep a separate `acc` list, or read `result.content`.

---

## P2

- **N11. Event ids reset on restart; the client drops the new events.** `EventBus._seq` is in memory. A tab opened before a restart (OOM-restart is expected on 512 MB) holds `cursorRef=150`; the server restarts counting from 1; `onEvent` ignores `id <= cursorRef` whenever `since !== 0` (`Chat.tsx:129-133`), so the **next ~150 events of the next turn are silently dropped**. Include a boot-epoch in event ids (or reset the cursor when `event_cursor < cursorRef`). Also `put_nowait` swallows `QueueFull` and the 2000-event ring silently skips events with no resync signal. **[Code]**
- **N12. `/preview` reads the whole file.** `files.py:115` (`read_text()[:400_000]`) and `:137` (`read_bytes`). **[Reproduced]** 150 MB `.log` → **+300 MB RSS** in one request; a 512 MB container dies, and the agent can create such a file and present it.
- **N13. Event-loop stalls remain.** `workspace_listing` does `sorted(ws.rglob("*"))` (full tree, twice per iteration, before the `[:80]` cap) (`loop.py:263-273`); `sync_workspace_files`, `workspace_tree` and `_finish`'s `meta.json` write are synchronous; `_exec_shell` calls blocking `proc.wait(timeout=5)` on the loop (`executors.py:89`). **[Code]**
- **N14. `chat_disk_usage` cache never invalidates.** It keys on the *chat root directory's* mtime, which does not change when files deep in `workspace/` change. **[Reproduced]** write 10 MB → still `0`. "Disk used" in `/files` is stale forever after first computation; `/api/files` also `fetchall()`s every row per request and the page loops all pages.
- **N15. `sync_workspace_files` rewrites `created_at` for every file on every sync** (`files_util.py:147-150`). **[Reproduced]** an untouched 2020-dated file moved forward on each sync. "Date" sort and the per-turn file attribution (`turnWindow`) are therefore meaningless for workspace/uploaded files, and N files cost N UPDATEs per sync.
- **N16. Large tool args are stored and broadcast in full.** `write_file` content (≤48 MB) is saved in `jobs.args`, again in `messages.meta`, again in `meta.json`, and sent in the `tool_call` SSE event into a replay buffer of up to 2000 events (`manager.py:40-53`, `loop.py:291-299`). A handful of big writes is hundreds of MB of RAM. **[Code]**
- **N17. Kill races.** A job killed between `_run` start and `_procs[...] = proc` is marked `killed`, but `_exec_shell` then starts the process and `break`s without killing it, leaving it orphaned and unwatched (`executors.py:76-87`, `manager.py:252-261`); non-shell jobs marked "killed" keep running and overwrite the status with `done`. **[Code]**
- **N18. Upload.** `MAX_UPLOAD_MB` is checked after the body is spooled; default is unlimited; no total quota; the `replace_id` form field is accepted and ignored (`chats.py:261`).

## P3

- Leftover debug hook in the hot path: `rate_limited()` prints on `DEBUG_LIMITER` (`auth.py:72-74`). Dead code: `client_ip`, `_inside`, `present_target`, `present_target_path`, unused `run_turn` params; `.env.example` documents `JOB_MEM_BUDGET_MB`, which nothing reads.
- Search: OR-semantics across terms, `snippet()` uses the *whole* query so multi-word queries return empty snippets, a renamed chat's FTS title row goes stale, and tool-output JSON is indexed.
- A failed `send()` restores the draft but leaves the optimistic bubble in the transcript (`Chat.tsx:395-416`).
- `OpenAIClient` hard-codes `temperature: 0.2`; some models reject it with a 400 that the UI blames on configuration.
- `web_search` attaches the same 400-char blurb to every citation (`search.py:196-205`).
- `Content-Disposition` fallback keeps control characters from agent-created filenames; h11 will reject the header (500) **[Code]**. PDF preview under `Content-Security-Policy: sandbox` may not render in Chrome's PDF viewer (**verify in a browser**).
- Packaging: agent libraries are unpinned in `requirements-agent.txt`; the archive ships `data/` (a chat DB) despite `.gitignore`.

## Test-suite gaps (why the above passed CI)

- **No bwrap in any test** — every suite sets `ALLOW_WEAK_ISOLATION=1`.
- Vacuous assertions: `no duplicate rows in All` compares ids to ids (always unique), `all jobs succeeded` accepts `running`, `files gone with chat` asserts `total >= 0`.
- Uncovered: `read_file`, interruption/restart mid-tool, editing a non-first message, concurrent regenerate, mid-stream model failure, auth guessing off `/login`.
- The first `ui.py` edit happens on the first message of a new chat, which hides N4.

## Suggested order

1. **N1** (fix + regression test), then N8's rlimits/quota and `/app` read-only.
2. **N2, N3, N4, N10** — each is a small, local change and each breaks something users hit within minutes.
3. **N7** (limiter in `require_auth`, min token length, trusted-CIDR) and **N5/N6/N9**.
4. **N11-N16** reliability for the 512 MB budget.
5. Make the tests honest: run one suite under real bwrap, replace the vacuous assertions, add the probes as regressions.

## Reproducing

```bash
python -m venv v && v/bin/pip install -r backend/requirements.txt
v/bin/python -I probe_a.py <repo>/agent-sandbox        # N2,N3,N5,N6,N10,N14,N15 and Round-1 #11/#12
v/bin/python -I probe_b.py <repo>/agent-sandbox [retry|auth|preview|toctou]   # N1,N7,N9,N12
python3 -I probe_ui.py <repo>/agent-sandbox v/bin/python   # N4 (needs Playwright + Chromium)
```

All probes use a throw-away `DATA_DIR`; none touch your data.
