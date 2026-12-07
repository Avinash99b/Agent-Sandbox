# Critic Review — Agent-Sandbox

**Reviewed:** 2026-12-07 · **Method:** static read of every source file in `backend/`, `frontend/src/`, `tests/`, plus `Dockerfile`, `docker-compose.yml`, `dev.sh`, `docs/SPEC.md` and the README. Nothing was executed (per request). Items marked **(verify)** need a one-line runtime check.

**Verdict:** larger and more complete than most projects of this scope, and the security hygiene in places is genuinely good (constant-time token compare, `realpath` path guards, DOMPurify, `--clearenv` for jobs, crash recovery). But there are real, reachable bugs concentrated in three areas: the static-file handler, the "fallback" isolation (which is not isolation), and the chat/SSE/upload state machines. Details, with fixes, below.

## Severity legend
- **P0** — security, data loss, or breaks a core promise
- **P1** — functional bug a normal user will hit
- **P2** — reliability / performance under the stated 0.2 vCPU · 512 MB budget
- **P3** — polish or spec-vs-code mismatch

---

## P0

### 1. Path traversal in the SPA catch-all — `backend/main.py:116-131`
`spa()` computes `target = DIST / full_path` and serves it whenever `target.is_file()`. `full_path` is taken verbatim from the request path and Starlette does not normalise `..`, so a raw client (`curl --path-as-is`) can request `/../../etc/passwd`, `/../../app/backend/config.py`, or `/../../data/app.db` and receive the bytes. `/proc/self/environ` would expose `OPENAI_KEY` / `AUTH_TOKEN`. Browsers pre-normalise `..`, which is why casual testing never shows it.
**Fix:** resolve and bound the path (`p = (DIST/full_path).resolve(); require `str(p).startswith(str(DIST.resolve())+os.sep)`), or delete the "serve anything under DIST" branch entirely and rely on the mounted `/assets` StaticFiles plus `index.html`.

### 2. The fallback sandbox provides no isolation — `backend/jobs/sandbox.py:152-165` vs `docs/SPEC.md §8`
When `bwrap` is unavailable, the job runs as **the same Unix user as the app**, with only a scrubbed env, `chdir` and rlimits. The spec's claim that "/data is owned by the app user with mode 700" protects other chats is false — the job *is* that user, so it can read `/data/app.db` (every chat, every stored path) and every other chat's `workspace/`. The central promise "the agent can only touch its workspace" does not hold in fallback mode, and only a log line warns. Anything that reaches this path (a malicious uploaded file, prompt injection, or a hostile user) can exfiltrate all chats.
**Fix:** run fallback jobs as the separate `agent` user with per-chat permissions, or refuse to boot without namespaces unless `ALLOW_WEAK_ISOLATION=1` is explicitly set.

### 3. Login rate-limit is trivially bypassable — `backend/auth.py:27-31`
`client_ip()` trusts `X-Forwarded-For` unconditionally, so a direct attacker can rotate the header per request and get unlimited login attempts. `_failures` is also an unbounded per-key `deque` dict (memory growth).
**Fix:** only honour XFF from a configured trusted proxy; otherwise use `request.client.host`. Cap/prune `_failures`.

### 4. `--size` ordering / stray token likely breaks every shell job — `backend/jobs/sandbox.py:138-146` (verify)
```
"--tmpfs", "/tmp",
"--size", str(tmpfs), "/tmp",
```
`bwrap --size BYTES` sizes the **next** filesystem option, so it must precede the `--tmpfs` it modifies; the trailing `/tmp` is an extra non-option token. If bwrap rejects it, **every** `exec_shell` job fails with an opaque "failed to start" while `detect_bwrap()` still reports "bwrap" (its probe uses a different flag set) — i.e. the app looks healthy and is 100% broken for shell work. Verify with one invocation; if it errors, use `--size <bytes> --tmpfs /tmp`.

---

## P1 — correctness and data integrity

### 5. SSE resume never advances → duplicated output after reconnect — `frontend/src/pages/Chat.tsx:119-122`, `backend/routes/chats.py:253`
`connect()` always puts `?last_event_id=<since>` in the URL. On auto-reconnect EventSource updates the `Last-Event-ID` **header**, but the query string is frozen at the original value, and the server prefers the query param (`int(last_event_id or last_event_id_header or 0)`). After any network blip the client replays from the stale cursor and re-appends already-rendered `delta` text — visibly duplicated/corrupted assistant messages.
**Fix:** send the cursor only via the header, or take `max(query, header)`.

### 6. FTS index not cleaned on regenerate — `backend/agent/loop.py:413-434`
`regenerate()` deletes assistant/tool rows but never removes their `search` rows, so `/api/chats?q=` keeps matching text that no longer exists. (`drop_index` is imported into `chats.py` but unused.)
**Fix:** `drop_index("message", id)` per deleted row (or a `DELETE ... ref_id IN (...)`).

### 7. FTS ranking is inverted — `backend/db.py:146-151`
FTS5 `rank` is *most negative = best match*. The query does `MAX(rank) … ORDER BY r`, i.e. worst-match-first, and then `LIMIT`s — so the best matches can be dropped from a busy result set.
**Fix:** `MIN(rank) AS r … ORDER BY r`.

### 8. `ensureChat()` can permanently dead-end the UI — `frontend/src/pages/Chat.tsx:274-288`
`createRef.current` is cleared inside `.then`; on failure it keeps the **rejected** promise, so every later `ensureChat()` returns that rejection and send/attach keep failing until a full reload.
**Fix:** clear the ref in `finally`.

### 9. Sidebar pagination uses a stale cursor → duplicate pages — `frontend/src/components/Sidebar.tsx:46-83`
`load` is memoised on `[q]` only but reads `cursor` from its closure; after page 1 the closure still holds the old cursor, so `load(false)` re-requests the same page (or skips one). The observer effect also omits `load`.
**Fix:** read the cursor through a ref, or add it to the deps and pass it explicitly.

### 10. "Edit last message" appends instead of replacing — `frontend/src/pages/Chat.tsx:407-410`
`editAndResend` just calls `send(text)`, persisting a **new** user message and leaving the edited one in place — the model then sees two user turns. This is not edit-and-resend.
**Fix:** add a backend "replace message N and truncate after N" endpoint, or delete the old message before sending.

### 11. Deleting a presented file also deletes the user's original upload — `backend/routes/files.py:149-162`
`present_file` records the *source* workspace path in `rel_path`; `delete_file(delete_from_workspace=True)` (the default) unlinks the present copy **and** that source. For an upload→present flow this is silent destruction of the user's original file, and the confirm text doesn't say so.
**Fix:** default `delete_from_workspace=false` for presented copies, or skip the twin when an `uploaded` record exists for it.

### 12. "All" scope de-duplication is ineffective → files listed twice — `backend/routes/files.py:44-51`
The dedup only collapses rows with an identical `stored_path`. An upload sits at `workspace/x` and its present twin at `present/x` (different paths), so both appear in "All" — exactly the case the code comment claims to prevent.
**Fix:** dedup on `(chat_id, rel_path)` / source identity, preferring `presented` over `workspace` over `uploaded`.

### 13. `present_file` name collisions overwrite silently — `backend/files_util.py:150-153`
`present_target` = `present/<safe_name(display)>`. Two workspace files presented with the same `display_name` write to one path, and `register_file` then *updates the existing row* — the earlier card now points at the newer content and the earlier deliverable is gone.
**Fix:** `unique_name(present_dir, display)`; always insert a new row for a new destination.

### 14. `history(limit=60)` can split a tool_call/tool_result pair → model 400 — `backend/agent/loop.py:177-214`
Truncating by message count can cut between an assistant message carrying `tool_calls` and its following `tool` messages. OpenAI-compatible endpoints reject a `tool_calls` id with no matching `tool` reply, breaking the turn.
**Fix:** truncate on turn boundaries and repair dangling `tool_calls` (keep pairs together via `tool_call_id`).

### 15. Aborted uploads leave orphan files — `backend/routes/chats.py:225-240`
A client disconnect makes `await file.read()` raise `ClientDisconnect`, caught by neither `except HTTPException` nor `except OSError`; the partial file stays on disk **and is never registered**, then reappears as an unowned "workspace" file (quota + confusion).
**Fix:** `except Exception` → `dest.unlink(missing_ok=True)` and re-raise.

### 16. `ToolCard` never leaves "backgrounded" — `frontend/src/components/ToolCard.tsx:71-85,165`
The chip is driven by `call.status` (snapshotted to `running` when the result row was written) and never updated from the polled `job.status`. A finished job displays "backgrounded (job_…)" indefinitely, and `live` stays true so the Kill button lingers.
**Fix:** display `job?.status ?? call.status`.

### 17. Presented-file cards only ever show under the last message — `frontend/src/pages/Chat.tsx:466,520-530`, `components/MessageView.tsx:163-177`
`files` is chat-wide but rendered only when `isLast`, so after two turns the newest assistant message lists **every** presented file (older turns included) while earlier messages show none.
**Fix:** attach presented files to the message/turn that produced them (the backend already stores `rel_path` / `message_id`).

---

## P2 — reliability and performance on the stated budget

### 18. Blocking I/O inside async handlers stalls the whole server
`_read_file` (`read_text` ≤256 KB), `_write` (≤48 MB), `_present_file` (`shutil.copyfile`, unbounded), `sync_workspace_files`/`disk_usage` (`rglob`/`os.walk`) and `workspace_tree` all run on the event loop. During a 1 GB copy or a 48 MB write, **all** SSE streams and requests freeze — precisely the workload this app exists to serve.
**Fix:** `asyncio.to_thread` / `run_in_executor`, or chunked streaming with yields.

### 19. `/api/files` does full-disk work per request, and the page multiplies it — `backend/routes/files.py:31-33,67-69`, `frontend/src/pages/Files.tsx:48-59`
Every call runs `sync_workspace_files` for **all** chats (recursive `rglob`) plus `disk_usage` for every chat root; the Files page then fetches *all* pages in a `while` loop, triggering the N-chat scan several times. On one core this is the most expensive path in the app and defeats the "virtualised" goal.
**Fix:** index on write (the write path already registers files), cache `disk_used`, and fetch pages on scroll instead of eagerly looping.

### 20. Memory watchdog under-counts — `backend/jobs/manager.py:332-338`
It compares job-group RSS against 420 MB, but the app itself uses 90–120 MB, so 420 + app exceeds the 512 MB cgroup and the kernel OOM-killer fires before the watchdog.
**Fix:** count total container RSS or lower the threshold to leave headroom.

### 21. Several in-memory maps grow for the process lifetime
`EventBus._buffers/_seq/_subs` (`manager.py:35-38`), `JobManager._done` (`manager.py:75`), `auth._failures`, and `loop._turns` are never pruned; `_buffers` retains up to 2000 full event payloads per chat and is not freed when a chat is deleted.
**Fix:** prune on chat delete and job completion; pop `_done` in `_finish` after the last waiter.

### 22. `ToolCard` Kill ignores graceful mode — `frontend/src/components/ToolCard.tsx:117`
The button always calls `killJob(id, true)` (SIGKILL), so the documented SIGTERM-then-escalate path is unreachable from the UI.

### 23. Race on rapid re-send: stale `idle` status — `backend/agent/loop.py:376-378,400-409`
`start_turn` cancels the previous task and immediately creates the new one; the cancelled task's `finally` still emits `status: idle`, which can land *after* the new turn's `status: thinking`, flipping the composer back to "send" mid-generation.
**Fix:** tag status events with the turn/stream id and ignore superseded ones client-side (or await cancellation first).

### 24. `kill()` escalation can throw inside a background task — `backend/jobs/manager.py:259-265`
`self.get(job_id)["status"]` raises `TypeError` if the row was deleted (chat deleted mid-kill). Guard for `None`.

### 25. Upload `unique_name` is check-then-create — `backend/jobs/paths.py:74-84`, `chats.py:222`
Two concurrent uploads of `report.pdf` can both pick `report.pdf` before either is created; the second clobbers the first. Use `open(..., "xb")` / `O_EXCL` with retry.

---

## P3 — spec-vs-code mismatches and polish

- **Model retries not implemented.** README/spec promise "retried with backoff (3×)"; `OpenAIClient.stream_step` raises on the first `>=400` and the loop shows an error bubble (`loop.py:94-96,316-323`).
- **Downloads are buffered in memory.** Spec §5 describes `fetch`+`ReadableStream`/StreamSaver streaming to disk; `api.download` does `await res.blob()` → whole file in RAM (`lib/api.ts:132-144`), contradicting the "never in browser memory" claim and risking phone-tab OOM on large files.
- **`web_search` scraping is fragile.** `_via_ddg` regex-parses `html.duckduckgo.com`; DDG often returns a JS/anti-bot page, so the model frequently receives `{"title":"search unavailable"}` as if it were a result (`agent/search.py:70-97`).
- **`moviepy` is documented but not installed** (`requirements-agent.txt` omits it). Spec also lists it.
- **Sidebar search "highlights matches"** is claimed in the README; the list renders plain titles (snippet unused).
- **`Sidebar.tsx:347` reads the global `location.pathname`**, not `useLocation()`, so the "All files" active state doesn't react to SPA navigation.
- **Network errors log the user out.** `App.tsx:36-42` sets `authState="out"` on *any* non-401 error, so a transient fetch failure shows the login screen instead of the offline banner.
- **`send()` loses the draft on failure.** `Chat.tsx:357-379` clears `input`/`pending` before the POST; if the POST fails the text and attachments are gone.
- **Files row geometry vs. inline confirm.** Rows have a fixed `height: ROW_H` (`Files.tsx:217-222`) but the delete confirmation renders inside that fixed box, overlapping the next row and drifting the virtual offsets.
- **`realpath`-then-open TOCTOU** on the path guard (`jobs/paths.py:103-114`): validated, then reopened by name — an agent-controlled symlink swap could redirect a write. Low severity; `dir_fd`/`O_NOFOLLOW` would close it.
- **`Content-Disposition` uses the raw filename** (`routes/files.py:117,126`); agent-created names can contain `"` (only uploaded/presented names pass `safe_name`), yielding malformed headers.
- **Weak test assertions** (`tests/smoke.py:116,171`): "all jobs succeeded" accepts `running`; "files gone with chat" asserts `total >= 0` (always true).
- **Theme-color mismatch.** `frontend/index.html` sets `#0f0f11` while `useTheme` uses `#131318`/`#f7f7f8` — a flash of the wrong colour on load.

---

## What's genuinely good
- Constant-time token compare; HttpOnly / SameSite=Lax / Secure cookie; Bearer support.
- `realpath`-based workspace guard that rejects `..`, absolute paths and symlink escapes for the file tools.
- Jobs: crash recovery to `lost`, per-process-group kill, tmpfs cap, tailed logs, `wait_seconds` to avoid token-burning polls.
- `--clearenv` + explicit `--setenv` so `OPENAI_KEY`/`AUTH_TOKEN` never reach the shell.
- Markdown → DOMPurify with a strict URI allowlist; SVG forced into an image context; `nosniff` throughout.
- SSE replay buffer, so a reconnect mid-turn doesn't lose output (the cursor bug in #5 is what undermines it).

## Suggested order of work
1. **#1** traversal, **#2** fallback isolation, **#3** XFF — security; and **#4** (verify) which may be breaking every shell job.
2. **#5** SSE resume, **#8** `ensureChat` dead-end, **#15** orphan uploads, **#11/#13** data loss.
3. **#18/#19** move blocking work off the loop and stop N-chat scans on read.
4. **#6/#7** FTS, **#14** history truncation, **#16/#17** UI state.
5. Reconcile the retry / streaming-download / moviepy / search-highlight documentation with the code.

---
*Items marked **(verify)** come from static reading; everything else is a direct code-path conclusion.*
