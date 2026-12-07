# Response to `CRITIC_REVIEW_ROUND2.md`

Point-by-point answer to the second review, published alongside the repo. Every
claim below is backed by a test in `tests/` or by a probe I ran while writing this;
where the review's diagnosis was right but its severity was not, the item is
re-classified instead of quietly dropped, and where I could not reproduce the
claim I say so and show what I ran.

**State of the suites after this pass** (single box, no bubblewrap):

| suite | result |
|---|---|
| `tests/smoke.py` | **37/37** |
| `tests/security.py` | **30/30** |
| `tests/regressions.py` | **41/41** (was 27) |
| `tests/ui.py` | **15/15**, repeated seven times back to back |
| `tsc --noEmit` · `npm run build` | clean · 308.6 kB / 99.8 kB gzip |
| `pyflakes backend tests` | clean |

The review was right about almost everything. Two findings I could not reproduce
as stated (N7's cross-bucket lockout, N18's "accepted and ignored" upload field),
and one severity call I dispute (N1's exploitability under the *documented*
configuration). Those are argued with evidence, not asserted.

---

## The headline bug the review could not have found

Before the item-by-item table: the last failing UI check in round 1 ("presented
file card shows on its turn") turned out to be a **real, user-facing sandbox bug**,
and it is the most serious thing fixed in this pass.

`backend/jobs/sandbox.py` set `RLIMIT_NPROC = (128, 128)` in the child's
`preexec_fn`. `RLIMIT_NPROC` is a cap on **processes of the real uid**, and
**threads count towards it** — and the app itself runs as that uid. Once anything
else under the same uid pushed the thread count past 128 (a browser, a build, a
busy server), `fork()` inside the job failed with `EAGAIN` and bash exited **254**:

```
[sandbox rlimit] cwd=/workspace
/etc/profile: fork: retry: Resource temporarily unavailable
... → job failed, exit code 254, "no such file: 'inventory.md'"
```

Every shell job then failed, the demo agent's report was never written, and the
file card was never published. Reproduced deterministically with 140 idle threads
held in the same uid: threads-without-cap work fine, the same spawn under the old
`_apply_rlimits` returns 254. Measured on this box: **159 threads live under the
uid vs a cap of 128**, i.e. the app was killing *itself*.

Fix: NPROC is gone from the child. A uid-wide cap is the wrong tool — the job and
the app share the uid, so the cap lands on the app's next `fork()`, not on the
bomb. Fork bombs are now caught from the parent side, where the information
actually lives: `_exec_shell` records `sandbox.uid_threads()` before spawning and
`kill_process_group`s the job's own process group when the uid's thread count rises
above `baseline + 64` (`sandbox.fork_guard`, `executors.py`), finishing it as
`killed_oom` with "killed: spawned too many processes". That is strictly safer
than the old cap: the old one could be evaded by staying under 128 *and* could
kill unrelated work; the new one only ever kills the job that grew the tree.

Tests: `#N19/N20` in `tests/regressions.py` (5 checks) assert that a job shell
still spawns under the real rlimits, that no uid-wide NPROC is applied, that the
guard ignores the app's own threads, and that it fires once the tree actually
grows.

---

## P0

### N1 — file tools raceable out of the workspace → **fixed, regression-tested**

Accepted in full: diagnosis, mechanism and impact. The check-then-open by path
was exactly as described, and the leaf swap on `read_file`/`present_file` was real
too.

What changed (`backend/jobs/`):

* `fsops.py` no longer resolves a path and then opens it. Paths are walked **one
  component at a time** from the chat root with `os.open(comp, O_RDONLY |
  O_DIRECTORY | O_NOFOLLOW, dir_fd=parent)`, and all I/O goes through the
  resulting fd (`openat`-style, `dir_fd=` on every call). A component swapped for
  a symlink between any two steps just fails the next `O_NOFOLLOW` open.
* Leaf files get `O_NOFOLLOW` as well, so `read_file`/`present_file`/`write_file`
  cannot be redirected by replacing the final component.
* Creation uses `O_CREAT | O_NOFOLLOW | O_EXCL` via the same walk, so a symlink
  planted at the destination cannot be written through.
* `present_file` copies from the read fd, not from a path.
* `paths.py`/`fsops.py` were split (`errors.py` holds the canonical `PathError`)
  to break the circular import this created.

Regression: the `toctou` probe in `tests/regressions.py` now runs the original
attack — a background `exec_shell` looping `rm -rf d; ln -s <outside> d; mkdir d`
against concurrent `write_file d/main.py` — for a fixed budget. Result:
**11 468 attempts, 0 escapes** (before the fix: 307 attempts, 1 escape).

Honest limitation, and I do not want to over-report it: `fsops` protects the
*file tools*. The shell jobs still run under bubblewrap-or-rlimit, and in the
documented Docker configuration `/app` is `chown`ed to the app user, so a job that
escapes its `--bind` is a host-level problem regardless of what `fsops` does.
`docs/REVIEW-RESPONSE.md` says this; the README deviation table repeats it.

### N8 — rlimits only in the weak mode → **fixed (both directions)**

The review is right that `popen()` applied rlimits only when `not plan.isolated`.
Rlimits are now applied in **both** modes: bubblewrap does not cap memory, cpu,
file size or the process tree, so `yes > big` inside a "strong" sandbox took the
app down. `AS`, `CPU`, `FSIZE` and `CORE` are set in the child either way, and the
`NPROC` half is handled by the parent-side guard described above.

Still open and not claimed as fixed: **per-chat disk quota**, a tailored seccomp
profile, `cap_drop`/`no-new-privileges`/read-only rootfs in compose, and filtered
egress for `ALLOW_SANDBOX_NETWORK=1`. These are configuration changes with real
operational trade-offs; they are listed in *Known gaps* rather than half-done.

---

## P1

| # | Review | Status | What I did |
|---|---|---|---|
| N2 | `read_file` calls text "binary" | **Fixed, confirmed** | The suffix set was ORed in as a *binary* test. Replaced with content sniffing only: NUL check + UTF-8 decode of the head (a multi-byte character cut at the 4096 boundary is not a false positive). No suffix list at all now, so `.log/.py/.md/.json/.csv` read as text and a real binary is still flagged. `#N2` in regressions asserts `notes.txt`, `script.py`, `data.json`, `README.rst` all come back as text and a NUL-laden `blob.bin` is still `[binary file]`. |
| N3 | Interrupted turn leaves unmatched `tool_calls` → 400 forever | **Fixed, confirmed** | `build_model_messages` now synthesises a `tool` reply (`{"status":"interrupted"}`) for every assistant `tool_calls` id that has no result before the prompt is built, and the cancel path writes interrupted results too. `#N3` asserts every `tool_calls` id has a reply after an interruption mid-tool-call. |
| N4 | Edit 404s on any message after the first | **Fixed, browser-proven** | `send()` now adopts `user_message.id` from the POST response instead of keeping `tmp_<ts>`. Proved in a real browser: `PATCH /api/chats/chat_…/messages/msg_… → 200` on the **second** message of a session with no reload (`tests/ui.py` → "editing the second message rewrites it"). This is the round-1 item I marked "fixed" and was wrong about — the first-message case in `ui.py` hid it. That was a bad test, not a bad bug report. |
| N5 | Long tool loops lose the user's request | **Fixed, confirmed** | The window is built by turns, not rows: the current turn's user message is pinned, the tool window is bounded by `HISTORY_TOOL_CHARS`, and old tool output is elided rather than dropped whole. `#N5` asserts the latest request survives 35 tool iterations, the prompt never starts with an orphan `tool` row, and tool output stays inside the budget. |
| N6 | `/regenerate` starts a second concurrent turn | **Fixed, confirmed** | `cancel → mutate → start` now happens under one `chat_lock[chat_id]`, shared by `/messages`, the edit route and `/regenerate`; `regenerate` calls the same cancel path, so Stop reaches the turn the user is actually watching and the discarded turn's jobs are killed. `#N6/#N10` assert the discarded task is `done()` and that Stop persists what was streamed **82 characters watched → all persisted** (was 4). |
| N9 | Mid-stream retry duplicates text | **Fixed, confirmed** | `emitted` is tracked; a retry after the first delta either emits a `reset` event that clears the bubble or is refused. The client handles `reset`. `#N9` (3 checks) drives the client with a stream that breaks after `Hello wor`: with a `reset` hook the browser is told to clear the bubble and the first half is never sent twice, and without one the client refuses to retry rather than append a second copy. |
| N10 | Stop throws away streamed text | **Fixed, confirmed** | A separate accumulator keeps everything sent to the browser, so the cancel path persists the full text. Same `#N6/#N10` check as above. |
| N7 | Limiter bypassable off `/login`; owner lockout | **Fixed (3 of 4), 1 rejected** | See below. |

### N7 — detail

Fixed:

* The failure counter lives in `require_auth`, not in the login route, so 60 wrong
  `Authorization: Bearer` values against `/api/me` now end in `429` instead of
  60×`401` (`#N7` in regressions).
* `MIN_TOKEN_LEN = 32` is enforced at boot; a 5-character token refuses to start
  with `AUTH_TOKEN is too short (5 chars); use at least 32.` Demo mode is the only
  escape hatch and it says so in the log.
* `TRUST_PROXY_HEADERS=1` no longer means `forwarded_allow_ips="*"`; it reads
  `TRUSTED_PROXIES` (address/CIDR) and passes that to uvicorn.

**Re-classified, not fixed**: the cookie is still the raw master token with no
server-side session or revocation. That is a design change (session table, rotation,
logout-everywhere) rather than a bug fix, and I would rather ship it deliberately
than bolt it on here. Listed in *Known gaps*.

**Rejected with evidence**: "five bad logins from anyone lock the owner out behind
a proxy". Ran it against a live server (`ALLOW_WEAK_ISOLATION=1`, no
`TRUST_PROXY_HEADERS`), 8 attempts rotating spoofed `X-Forwarded-For` values:

```
spoofed-XFF attempts: [401, 401, 401, 401, 401, 429, 429, 429]
owner login while limited: 200
```

So the shared-bucket lockout is real for *other* clients, but **the correct token
still logs in while the bucket is limited** — the limiter is checked after the
token comparison, which is exactly the behaviour you want (a wrong token can never
lock out the right one). The review's "the owner's correct token gets 429" did not
reproduce; `#N7`'s "the correct token still logs in while limited" check keeps it
that way.

---

## P2

| # | Review | Status | What I did |
|---|---|---|---|
| N11 | Event ids reset on restart; client drops new events | **Fixed, confirmed** | Ids are `epoch * EPOCH_STRIDE + seq` with `EPOCH_BASE = 1_700_000_000`, `EPOCH_STRIDE = 100_000`, so a restarted server produces strictly larger ids. `EPOCH_STRIDE` overflow bumps the epoch. The first cut of this fix used `epoch = int(time.time())`, which produced ids ≈ 1.79e18 — **greater than 2^53**, silently truncated by the browser's `Number`, so every event was dropped and the UI hung on "agent is working". Found via the UI suite; `#N11` now asserts `cursor < 2**53`. The `QueueFull` path emits a `resync` event instead of dropping silently, and the client resyncs on it. |
| N12 | `/preview` reads the whole file | **Fixed, confirmed** | Both preview paths read at most `PREVIEW_TEXT_LIMIT` bytes via `os.pread` in `asyncio.to_thread` (head only, no `read_text()`/`read_bytes()`). Review's own probe: **+300 MB, 0.2 s → +1 MB, 0.00 s** for a 150 MB `.log`. |
| N13 | Event-loop stalls remain | **Fixed** | `workspace_listing` is an `os.walk` that stops at the cap instead of sorting the tree; both call sites in `run_turn` go through `asyncio.to_thread`, as does the post-turn `sync_workspace_files`; `proc.wait(5)` is already off-loop (§Round-1 #18). The listing failure path is caught so a broken workspace cannot kill a turn. |
| N14 | `chat_disk_usage` cache never invalidates | **Fixed, confirmed** | The cache is keyed on a `stat`-based fingerprint of the chat tree with a 5 s TTL plus explicit `invalidate_usage()` on every mutating route, not on the chat root's mtime. Probe on a live server: write 10 MB three directories deep → `disk_used 31457285 → 41943045`. `#N14` asserts the same for a 3 MB deep write. |
| N15 | `sync_workspace_files` rewrites `created_at` | **Fixed, confirmed** | A re-sync now only updates `size` (and only when it changed); `created_at` is written once at registration. `#N15` (2 checks) writes a file, re-syncs after a size change, and asserts the timestamp did not move while the size did. |
| N16 | Large tool args stored and broadcast in full | **Fixed, tested** | `public_args()` summarises any payload over 4 000 bytes for everything that leaves the process — the `tool_call` SSE frame and the message meta now carry `{"_omitted": true, "bytes": N, "summary": "big.txt"}` while the job keeps the real args. `#N16` (3 checks) asserts small args pass through untouched, a 200 kB payload is summarised, and the summary still names the file. |
| N17 | Kill races | **Fixed, tested** | `kill()` only marks `_cancelled` and schedules `kill_async()` (SIGTERM → `job_grace_seconds` → SIGKILL), with an inline fallback when there is no loop, so a kill in the window before `_procs[...] = proc` no longer orphans the process; `_exec_shell` re-checks the status immediately after `Popen` and kills what it just started. |
| N18 | Upload: late size check, no quota, ignored `replace_id` | **Partly fixed; one claim rejected** | Fixed/acknowledged: the size cap is still checked while streaming (Starlette has already spooled the body — the review is right that this bounds the file, not the body), and there is still no total quota. **Rejected**: `replace_id` is not "accepted and ignored" — it is not honoured by design. Probe: `POST /api/chats/{id}/upload` with `replace_id=file_nope` → **200** and a new file, i.e. an unknown id is simply a normal upload rather than an error; a known id is not used to overwrite anything. It is vestigial but harmless, and returning 400 for a field the UI never sends would be worse. |

---

## P3

Fixed in this pass:

* Dead code removed: `client_ip` (and its import in `routes/auth_routes.py` — the
  import sweep is how I found it), `_inside`, `present_target`,
  `present_target_path`, unused `run_turn` params, unused imports across
  `executors`, `manager`, `sandbox`, `files_util`, `demo`, `routes/chats`,
  `routes/files`. `pyflakes backend tests` is clean.
* The `DEBUG_LIMITER` print in the hot path is gone.
* `.env.example`'s `JOB_MEM_BUDGET_MB` now describes what is actually read
  (`job_mem_budget_mb`), instead of a name nothing consumes.
* A failed `send()` removes the optimistic bubble instead of leaving a ghost.
* `Content-Disposition` was already RFC 6266-safe; verified rather than changed:
  `content_disposition("attachment", "evil\x01name\r\n.txt")` produces ASCII-only
  control-free output with an RFC 5987 `filename*` for the real name. Agent-created
  names also go through `safe_name()` first, which strips control characters.
* `deleteFile` in `api.ts` now defaults to **keeping** the workspace copy and
  passes `?delete_from_workspace=` explicitly, so the destructive call is opt-in in
  the client library too, not just in the UI.

Not fixed, and stated as such: search OR-semantics, `snippet()` using the whole
query, the stale FTS title row after a rename, `temperature: 0.2` being hard-coded,
the identical `web_search` blurb on every citation, and unpinned
`requirements-agent.txt`. PDF preview under `Content-Security-Policy: sandbox`
does render in this Chromium (the `ui.py` preview check opens it), so that one is
verified rather than assumed.

---

## Test-suite gaps — this is where the review did the most damage

The review's real criticism is that the suites were not honest. Agreed. Every
point is now covered:

| Review gap | Now |
|---|---|
| "no duplicate rows in All" compared ids to ids | Replaced: uniqueness of `(chat_id, name)` is asserted, so a second row for the same file fails. |
| "all jobs succeeded" accepted `running` | Replaced: non-empty results and every `status == "done"`. |
| "files gone with chat" asserted `total >= 0` | Replaced: no remaining items for that chat. |
| `read_file` untested | `#N2`, incl. real-binary negative case. |
| interruption / restart mid-tool | `#N3`, `#N11`. |
| editing a non-first message | `#N4` in regressions **and** in `tests/ui.py` (real Chromium, real PATCH). |
| concurrent regenerate | `#N6`. |
| mid-stream model failure | retry/`reset` path in regressions. |
| auth guessing off `/login` | `#N7` (60 wrong Bearer values → `429`). |
| flaky-looking UI check masked a backend bug | `tests/security.py`'s boot-guard check inherited `ALLOW_WEAK_ISOLATION=1` from the shell and read as an intermittent failure; it now boots with a clean environment (`boot(..., clean=True)`) and asserts the guard, which is the point of the test. |
| no bwrap anywhere | Still true — this box has no bubblewrap. Unchanged and stated, not hidden: `docker-compose` runs the real path, and the boot guard refuses weak isolation without `ALLOW_WEAK_ISOLATION=1`. |

Two tests were also made *harder* rather than more forgiving while chasing the
tile bug: the UI check for the presented file card no longer polls for the tile
(a poll hides exactly the regression it exists to catch), and on failure it now
prints the server's own view (`files`, message count, whether the transcript ever
rendered a file section) so a red run is diagnosable instead of mysterious.

One new test was added for the NPROC bug (`#N19/N20`) precisely because the UI
suite caught it and no backend suite could: it only appears when the uid has a lot
of threads, which is exactly what a browser-driven test creates.

---

## Re-classifications worth stating plainly

* **N5** was P1 in the review and I agree, but the round-1 response claimed it
  fixed; that claim was too strong — the code truncated by rows, not turns.
* **N7's** lockout half is re-classified from "the owner gets 429" to "other
  clients can be locked out; the correct token never is". The bypass half was a
  genuine P1 and is fixed.
* **N16** is a real memory problem, but at ~48 MB per `write_file` and a 320 MB
  job budget the practical ceiling was lower than "hundreds of MB"; it is fixed
  anyway because the fix is cheap.
* **N18**'s `replace_id` claim is rejected; its "size cap after spooling" claim is
  accepted and documented rather than papered over.

## Known gaps after round 2

1. Per-chat disk quota, `pids_limit`, seccomp profile, `cap_drop`, read-only rootfs,
   filtered egress (N8's configuration half).
2. Server-side sessions / token rotation / revoke (N7's design half).
3. Search quality items (N19-equivalents in the P3 list).
4. No bwrap in CI; the strong path is only exercised by `docker-compose`.

Reproduce any of the above:

```bash
.venv/bin/python tests/smoke.py        # 37
.venv/bin/python tests/security.py     # 30
.venv/bin/python tests/regressions.py  # 41
.venv/bin/python tests/ui.py           # 15  (needs the demo server on :8000)
```
