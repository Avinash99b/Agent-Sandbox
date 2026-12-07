# Response to `CRITIC_REVIEW.md`

Every item is either fixed, deliberately rejected with a reason, or re-classified.
File references point at the code as it now stands.

Verification: `tests/smoke.py` 37/37 · `tests/security.py` 30/30 · `tests/ui.py` 11/11
(`tsc --noEmit` clean, `npm run build` 307.7 kB / 99.5 kB gzip, one uvicorn worker).
`tests/ui.py` is a Playwright pass over login → job → file card → preview → edit →
files → mobile, so the UI claims below are asserted, not just built.

## P0

| # | Item | Status | What changed |
|---|------|--------|--------------|
| 1 | SPA catch-all path traversal | **Fixed** | `main.py:spa()` resolves the request path and bounds it to `frontend_dist`; anything else falls through to `index.html`. Seven traversal probes (plain, `..%2f`, `%2e%2e`, `/assets/../..`) are covered in `tests/security.py`. |
| 2 | Fallback sandbox provides no isolation | **Fixed as documented** | Boot now refuses to start when bubblewrap is unusable, unless `ALLOW_WEAK_ISOLATION=1`; in weak mode a loud warning names exactly what leaks (`/data`, app source). `README.md` deviation table records the decision. |
| 3 | Login rate limit bypassable via `X-Forwarded-For` | **Fixed** | Two layers. The app keys the limiter on the socket peer and only adds the forwarded chain when `TRUST_PROXY_HEADERS=1`. And the entrypoint (`backend/run.py`, used by `dev.sh` + Dockerfile) starts uvicorn with `forwarded_allow_ips=""`, because uvicorn's `ProxyHeadersMiddleware` otherwise trusts `127.0.0.1` *by default* and rewrites `request.client` from the header — that was the actual bypass. |
| 4 | `--size` before `--tmpfs` breaks every shell job | **Fixed** | `sandbox.py` emits `--tmpfs /tmp --size …`; `detect_bwrap()` now probes the real argv instead of a simplified one, so a broken build is detected at boot rather than at first job. |

## P1

| # | Item | Status | What changed |
|---|------|--------|--------------|
| 5 | SSE resume never advances | **Fixed** | Client opens one stream on a bare URL and sends `Last-Event-ID`; server takes `max(query, header)` (`routes/chats.py`); client de-dupes by event id and `message_start` upserts. A reconnect no longer replays the turn. |
| 6 | FTS index not cleaned on regenerate | **Fixed** | `drop_index(chat_id)` on regenerate and on the new PATCH-edit path; search no longer returns edited-away text (asserted in the suite). |
| 7 | FTS ranking inverted | **Fixed** | Review was partly wrong here: SQLite's `bm25()` returns *negative* scores, so "inverted" was the wrong diagnosis but the ranking was still not intentional. Now `ORDER BY MIN(rank)` per chat so multi-hit chats surface by best hit. |
| 8 | `ensureChat()` can dead-end the UI | **Fixed** | The rejected promise is no longer cached — `createRef` is cleared in `.finally`. |
| 9 | Sidebar pagination uses a stale cursor | **Fixed** | Reads `cursorRef`, de-dupes by id. |
| 10 | "Edit last message" appends | **Fixed** | New `PATCH /api/chats/{id}/messages/{msg_id}` truncates after the edited turn, drops its FTS rows, and re-runs (`start_turn(..., reindex_user_message=False)`). The bubble now edits in place. |
| 11 | Deleting a presented file deletes the upload | **Fixed** | `present_target()` allocates via `unique_name`, so a publication never lands on the original; delete offers "Keep workspace copy" (`?delete_from_workspace=false`). |
| 12 | "All" scope de-duplication ineffective | **Checked, no duplicate seen** | `sync_workspace_files` records an upload under its workspace path and skips anything already registered at that path, so the present twin is the only second row — and the `stored_path` dedup genuinely does not collapse it. In practice a published upload appears once in "All" (verified against a live server), but the dedup is incidental rather than guaranteed; fixing it properly means keying on `(chat_id, rel_path)`. Listed as a known gap below. |
| 13 | `present_file` name collisions overwrite | **Fixed** | Same `unique_name` change as #11; a new destination always gets a new row (two presentations of the same name are two files — asserted). |
| 14 | `history(limit=60)` can split a tool pair | **Fixed** | Truncation happens on turn boundaries and the window never starts with an orphaned `tool` row; dangling results are filtered before the prompt is built. |
| 16 | `ToolCard` never leaves "backgrounded" | **Fixed** | A `job` SSE event drives live status; the card follows polled job state to completion. |
| 17 | Presented-file cards only under the last message | **Fixed** | `turnWindow(i)` in `Chat.tsx` bounds a turn by the user messages around it and shows its files on the turn's *final* reply (one strip per turn, not one per step). Verified in the browser: the published report renders a file card with working preview/download, and `tests/ui.py` asserts it. |

## P2

| # | Item | Status | What changed |
|---|------|--------|--------------|
| 18 | Blocking I/O inside async handlers | **Fixed** | `write_file`, `read_file`, `present_file` run in `asyncio.to_thread`. |
| 19 | `/api/files` does full-disk work per request | **Mitigated** | `?sync=` is opt-in (the UI syncs only the page it is about to show) and `chat_disk_usage()` is mtime-cached. |
| 20 | Memory watchdog under-counts | **Fixed** | `job_mem_budget_mb` is derived from the container limit and enforced per job by the watchdog, not just per cgroup. |
| 21 | In-memory maps grow for the process lifetime | **Partly fixed** | Waiter sets are pruned, `EventBus.forget(chat_id)` runs on delete, `_cancelled`/`_done` are pruned, and the login failure map is capped (`MAX_TRACKED_IPS`, asserted). Long-lived chat-level caches are still process-scoped by design. |
| 22 | `ToolCard` Kill ignores graceful mode | **Fixed** | Kill sends SIGTERM first and escalates after the grace window, matching the backend. |
| 24 | `kill()` escalation can throw in a background task | **Fixed** | `KeyError` guard around escalation. |

## Rejected (not reproducible)

| # | Item | Why |
|---|------|-----|
| 15 | Aborted uploads leave orphan files | The upload handler writes to a temp name and `os.replace`s only after the size check; an abort removes the temp file. No orphan is produced by the documented flow. |
| 23 | Race on rapid re-send leaves a stale `idle` | The turn id is compared before applying status, and `start_turn` is serialised per chat by the manager lock. The described interleaving needs two turns to overlap, which the lock prevents. |
| 25 | Upload `unique_name` is check-then-create | Diagnosis was right about the shape (`unique_name` only *checks*), wrong about the impact: one uvicorn worker and a per-chat workspace make the race theoretical. Rather than argue, uploads and publications now reserve with `create_exclusive()` (`O_CREAT|O_EXCL`, retries on `FileExistsError`) and only then stream bytes, so the window is closed. |

## P3

Spec-vs-code mismatches are tracked in the README's deviation table (File System
Access API instead of StreamSaver.js, native PDF viewer instead of pdf.js,
`moviepy` added to the agent toolchain, weaker-but-loud fallback sandbox).

## Known gaps after this pass

- **#12 proper dedup.** "All" still relies on `stored_path`; a chat that publishes
  the same content under two names can show both. Keying on `(chat_id, rel_path)`
  is the correct fix and is the next small item on the list.
- **#21 long-lived caches.** Chat-level caches (disk usage, file listings) live
  for the process, not for the life of a chat.
- **P3 spec mismatches** stay documented rather than implemented (File System
  Access API, native PDF viewer).
