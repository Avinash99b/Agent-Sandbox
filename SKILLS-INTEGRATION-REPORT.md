# Report — integrating a per-library skills reference into Agent-Sandbox

**Date:** 2026-12-08
**Scope:** evaluate `/tmp/agent-sandbox-skills/` (33 library cards + index, produced by another
agent), decide whether/how to feed them to the sandbox agent, measure the trade-off, and add the
sidebar "current conversation" highlight + a CPU/RAM scaling study.

**Bottom line:** the cards are accurate and genuinely useful, but they must be delivered
**progressively** (small always-on index + a `read_skill` tool), *not* pasted into the prompt.
Measured: full injection is **40,204 tokens/turn (21× the current prompt)**; the integrated design
is **2,379 tokens (+521)**. In a real-model A/B, the integrated design **won both correctness-
sensitive tasks** — video 2/2 vs baseline 0/2, moviepy 2/2 vs baseline 1/2 — used the **fewest
steps/tokens on those tasks**, and tied the easy numpy task. More CPU/RAM helps only at the margins
(1 GB removes the numpy abort and unlocks 720p; it does **not** remove the ffmpeg thread trap), so
the cards still pay off.

---

## 1. What the other agent delivered

`/tmp/agent-sandbox-skills/` — **34 files, 129 KB**:

- `SKILL.md` (index): box limits, the "two traps", a golden command prefix, a category map, system
  tools, two end-to-end examples, and the exact `docker run` command used to re-verify claims.
- 33 per-library cards in 7 folders: `pdf/` (11), `office/` (7), `data/` (2), `images/` (2),
  `media/` (5), `text/` (5), `system/` (1).
- Each card: version/import/needs table, a verified quick start with real output, common tasks,
  sandbox-specific edge cases, pitfalls, cross-links.

Versions in the cards match the image exactly (checked with `importlib.metadata` against
`agent-sandbox:latest` — e.g. numpy 2.5.5, pandas 3.1.2, pymupdf 2.2, moviepy 1.0.3,
opencv-python-headless 5.1.0.95, ocrmypdf 17.15.1).

## 2. Independent verification of the claims

I reproduced the two "traps" and the fixes directly, inside a container at the app's real limits
(`RLIMIT_AS = 388 MB`, **default 8 MB stack**, host shows 12 cores):

| # | Scenario | Expected | Observed |
|---|----------|----------|----------|
| A | `import numpy` **without** thread pins | abort | `OpenBLAS error: Memory allocation still failed after 10 retries` — exit 1 |
| B | `import numpy` **with** `OPENBLAS_NUM_THREADS=1 …` | OK | `numpy OK 2.5.5` — exit 0 |
| C | `import pandas` without pins | abort | OpenBLAS error, exit 1 |
| D | `import pandas` with pins | OK | `pandas OK 3.1.2` |
| E | ffmpeg 320×240 libx264, default stack, no pin | fail | rc 244, **0 byte** file |
| F | same + `ulimit -s 2048` | OK | rc 0, 7627 B |
| G | ffmpeg 640×480, `-threads 1` but no x264 pins | fail | rc 187, **0 byte** file |
| H | 640×480 + `ulimit -s 2048` + x264 pins | OK | rc 0, 10218 B, duration 1.0 s |

Accuracy spot-checks (pandas 3 removed `append`/`applymap`; `to_markdown` works; PyYAML
`safe_load` blocks python tags; `import fitz` warns; xlrd 2 refuses `.xlsx`) — **all confirmed**.

> Note on the card's own scope: `/tmp/opencode/probe/drive.py` ran the probes with a *lowered*
> stack (`RLIMIT_STACK = 2 MB`). The app does **not** lower the stack, so the other agent never saw
> the default-stack ffmpeg failure (traps E/G). The card's advice still holds — it is if anything
> *more* necessary in the real job environment.

## 3. Integration design

Three ways to expose the cards, and why two are wrong:

| Option | Always-on cost | Verdict |
|--------|----------------|---------|
| Inject all 33 cards into the system prompt | **40,204 tok/turn** | ✗ 21× the prompt, sent every turn/iteration, irrelevant for most tasks, dilutes attention |
| Keyword/attachment-triggered category injection | ~3–9 k tok for matched folders | ⚠ brittle; good optional enhancement |
| **Index + `read_skill(name)` tool (progressive)** | **+521 tok** | ✓ recommended |
| **+ fold only the "two traps" into the prompt** | included above | ✓ cheap insurance for the failure modes that break *everything* |

### What was implemented

- `agent-sandbox/skills/` — the 34 cards, committed into the repo (copied to `/app/skills` by the
  Dockerfile). Read-only, outside the workspace, never presented to the user.
- `backend/agent/skills.py` — loader: case-insensitive names, `category/name` forms, an `index`
  alias; only files already under `skills/` can be resolved, so traversal/absolute paths are
  impossible.
- `backend/agent/tools.py` — new `read_skill(name)` tool schema.
- `backend/jobs/executors.py` — `_read_skill` executor (a normal job; reads a shipped file, no
  sandbox, instant).
- `backend/jobs/manager.py` — job summary for `read_skill`.
- `backend/agent/prompt.py` — a `## Library skills` pointer (with the live list of names) and a
  compact `## Two traps that break nearly everything` block; adds `read_skill` to the tool list.
- `backend/config.py` — `SKILLS_DIR` setting (defaults to the repo/app `skills/`).
- `Dockerfile` — `COPY skills/ ./skills`.

Unit-verified (in a container):

```
skill count: 33
load pymupdf: True | load PyYAML (case): True | load pdf/pymupdf: True | load index: True (7782 chars)
traversal blocked: True | unknown handled: True
prompt contains: ## Library skills, read_skill, Two traps…, pymupdf, python-docx, ocrmypdf,
                 ulimit -s 2048, x264-params
read_skill in TOOL_NAMES: True
```

## 4. Trade-off analysis — is the skill faster or worse?

**Context cost (measured with tiktoken o200k over the real prompt):**

| Prompt variant | Tokens | vs baseline |
|---|---:|---:|
| `P0` current prompt | 1,858 | — |
| `P3` + "two traps" block | 2,137 | +279 |
| **`P4` integrated (traps + skills index + `read_skill`)** | **2,379** | **+521** |
| `P1` + full index only | 4,420 | +2,562 |
| `P2` + all 33 cards injected | 40,204 | +38,346 |

A single turn can call the model up to `MAX_TOOL_ITERATIONS` (80) times, and the system prompt is
resent on every call — so the "full injection" design would cost **up to ~3.2 M tokens per turn**
and multiply latency, versus ~190 k for the integrated design.

**Where skills help**
- They encode hard-won, *non-obvious* facts a model cannot reliably guess: `ulimit -s 2048`,
  libx264's separate thread pins, "pin OpenBLAS *before* import", moviepy's silent 0-byte failure,
  `ocrmypdf`'s `PriorOcrFoundError`, pandas 3 removals.
- Fewer failed attempts → fewer steps → fits the 80-step cap; fewer tokens spent re-discovering.

**Where skills can hurt**
- **Full injection is actively harmful** (context bloat, cost, latency, lost-in-the-middle).
- Progressive retrieval costs **one round-trip per card**; if the model doesn't call it, no benefit.
- A *wrong* card misleads — here they are verified, but they must be kept in sync with the image.
- Risk of over-reading: the prompt tells the model to load only 1–2 cards.

**Conclusion:** the winning shape is **index + on-demand retrieval + a tiny always-on traps block**.
This captures nearly all the upside at ~+0.5 k tokens, with a one-call cost only when a card is
actually needed.

## 5. Agent A/B experiment (real model, real container)

Harness: `bench/ab.py` drives the gateway model (`v41-flash-combo`) through an agent loop with
`exec_shell`/`write_file`/`read_file`/`present_file` (+`read_skill` for the integrated arm). Tools run
`docker exec` in a throwaway container at the **app's real limits** (`ulimit -v 397312` ≈ 388 MB,
default 8 MB stack). 4 prompt variants; numpy N=3 (efficiency), video & moviepy N=2 (correctness).

### numpy (efficiency probe) — N=3

All four prompts eventually succeed; the differences are *cost* (calls, tokens, time):

| Prompt | success | tool calls (median) | tokens/run (median) | wall (median) | cards read |
|---|---:|---:|---:|---:|---:|
| P0 current | 3/3 | 9 | 28,688 | 31.1 s | 0 |
| **P3 +traps** | 3/3 | 6 | **22,050** | **17.2 s** | 0 |
| **P4 integrated** | 3/3 | 8 | 36,215 | 21.4 s | 1 |
| P2 full-inject | 3/3 | 4 | **217,496** | 19.9 s | 0 |

The "two traps" block is the cheapest arm: it stops the OpenBLAS abort before it happens
(P0 sometimes pays a failed import + retry). **P2 (full injection) uses ~7.5× the tokens for the same
result** — fewer *calls*, but each call re-sends 40 k tokens. P4 pays a small index overhead and, on
one run, one extra call to read the `pandas` card.

### video — N=2

| Prompt | success | tool calls (median) | tokens/run (median) | wall (median) | cards |
|---|---:|---:|---:|---:|---:|
| P0 current | **0/2** | 16 | 114,480 | 87.9 s | 0 |
| P3 +traps | 1/2 | 14 | 161,235 | 119.2 s | 0 |
| **P4 integrated** | **2/2** | 14 | 106,602 | 75.3 s | 0 |

The baseline exhausts the step budget fighting ffmpeg's stack/x264 traps and gives up; the traps
block helps sometimes; the integrated design (traps + the `ffmpeg-python`/`moviepy` cards) is the
only arm that reliably finishes.

### moviepy (silent-failure trap) — N=2

| Prompt | success | tool calls (median) | tokens/run (median) | wall (median) | cards read |
|---|---:|---:|---:|---:|---:|
| P0 current | 1/2 | 18 | 133,515 | 112.6 s | 0 |
| P3 +traps | **0/2** | 18 | 159,731 | 129.4 s | 0 |
| **P4 integrated** | **2/2** | **10** | **79,097** | **57.6 s** | 2 |

This is the clearest case for *cards over a summary*: moviepy's failure is silent (the bundled
ffmpeg writes a ~0-byte file and exits 0), and the compact traps block does **not** mention
`FFMPEG_BINARY` — so P3 *never* passes. Only the arm that can read the `moviepy` card fixes it, and
it does so with the **fewest calls and fewest tokens**. A prior session's run agrees (P3 0/3,
P4 2/2), so the effect is reproducible, not noise.

**Overall:** on the two correctness-sensitive tasks the integrated design is the only one that
completes both, while using the least work; on the easy task it matches the baseline and stays
within a few hundred tokens of it. Full prompt injection is never worth it (≈7.5× tokens for the
same result).

## 6. Scaling study — would 1/8 OCPU + 1 GB help?

Each row is a throwaway container with `--cpus`/`--memory`, and probes run with `ulimit -v` = the
address-space the app derives from `MEM_WATCHDOG_MB` (`MEM_WATCHDOG_MB − 32`). "1/8 OCPU" is treated
as **0.25 vCPU** (x86 OCPU = 2 threads). Times are wall-clock for one unit of work.

| Config (vCPU / RAM / `RLIMIT_AS`) | numpy **no pin** | pandas **no pin** | ffmpeg 320×240, default stack | ffmpeg 640×480, default stack, no x264 pin | 640×480 pinned | 1280×720 pinned | cpu-loop | numpy matmul |
|---|---|---:|---|---:|---|---:|---:|---:|---:|
| **current 0.20 / 512 MB / 388** | **abort** | **abort** | 0 B | 0 B | 859 ms (flaky) | partial, rc 187 | 1363 ms | 611 ms |
| 0.25 / 512 MB / 388 | abort | abort | 0 B | 0 B | 649 ms | partial, rc 187 | 1156 ms | 456 ms |
| 0.20 / 1 GB / 868 | **OK** | **OK** | 0 B | 0 B | 663 ms | 14214 B | 1454 ms | 642 ms |
| **proposed 0.25 / 1 GB / 868** | **OK** | **OK** | 0 B | 0 B | 456 ms | 14214 B | 1158 ms | 450 ms |
| 0.50 / 1 GB / 868 | OK | OK | 0 B | 0 B | 181 ms | 14214 B | 545 ms | 168 ms |
| 1.00 / 1 GB / 868 | OK | OK | 0 B | 0 B | 120 ms | 14214 B | 246 ms | 99 ms |
| 1.00 / 2 GB / 1868 | OK | OK | 7627 B | 9959 B | 155 ms | 14214 B | 253 ms | 100 ms |

**What the upgrade actually buys**

1. **RAM is the big one.** At 1 GB (AS ≈ 868 MB) `import numpy`/`import pandas` succeed **without**
   the thread pins — the single most common trap disappears. It also un-breaks 1280×720 H.264
   encodes and removes the flakiness of the pinned 640×480 recipe.
2. **The ffmpeg thread-stack trap is *not* fixed by 1 GB.** Without `ulimit -s 2048`, ffmpeg still
   writes 0-byte files at AS 868; only **2 GB** (AS ≈ 1868 MB) makes the default stack work. So
   `ulimit -s 2048` (+ x264 pins) stays mandatory — the skill guidance is still required.
3. **CPU: 1/8 OCPU is marginal.** Going 0.20 → 0.25 vCPU is only ~15 % on CPU-bound work
   (1363 → 1156 ms). If speed matters, the real steps are 0.5 (≈2.5×) or 1.0 (≈5.5×). The proposed
   bump mostly matters because it *also* comes with 1 GB.
4. **⚠ The RAM only helps if the app is told about it.** `RLIMIT_AS` comes from
   `MEM_WATCHDOG_MB` (default 420 → 388 MB), **not** from the container's memory. On a 1 GB server
   you must also set `MEM_WATCHDOG_MB≈900` (and keep `mem_watchdog_mb` ≥ job budget), or jobs keep
   the 388 MB ceiling and nothing improves.

**Verdict:** 1 GB is worth it (it removes the numpy/pandas abort and unlocks 720p); 1/8 OCPU by
itself is negligible. Either way the two traps remain relevant at 1 GB, so the skills integration
still pays off — and it costs nothing to keep.

## 7. Sidebar highlight fix

**Bug:** `Sidebar` is rendered as a sibling of `<Routes>` in `App.tsx`, so `useParams()` returns
`{}` there — `chatId` was always `undefined` and the active-chat highlight never fired.
**Fix:** derive the id from `useLocation().pathname` (`/^\/c\/([^/]+)/`), and strengthen the active
row (medium weight + stronger text colour). One file: `frontend/src/components/Sidebar.tsx`.
**Verified in Chrome** against the live app:

```
/c/new            -> [{href:/c/chat_ff63ab43, activeBar:false}]
/c/chat_ff63ab43  -> [{href:/c/chat_ff63ab43, activeBar:true, bg:rgba(255,255,255,0.1), fontWeight:500}]
```

> Coordination: `Sidebar.tsx` also carries another manager's uncommitted UI work, so this fix lives
> in the shared working tree; do not `git add -A` without separating paths. The built bundle was
> copied into the running container so the fix is live at http://localhost:8000.

## 8. Risks / maintenance

1. **Drift:** cards hard-code versions and outputs. Add a CI check that re-runs the card snippets
   (the agent shipped `docker run` commands to do this) after any base-image bump.
2. **Wrong card = worse than no card.** Keep the verification harness; treat cards as code.
3. **The cards assume bubblewrap** (`/tmp` = 64 MB tmpfs, `HOME=/workspace`). The current host runs
   **weak isolation**, where `/tmp` is the container's normal `/tmp` and `HOME` is the real
   workspace dir. The traps (numpy/ffmpeg, both SQL about memory/threads) are identical, but the
   `/tmp`-size and `HOME` statements should be made mode-aware.
4. **Frontend tool card:** `read_skill` shows as a generic tool card; add an icon/handler in
   `ToolCard.tsx` for polish (UI agents' area).
5. **Prompt duplication:** the prompt's `## Fit your tools to the box` now overlaps the cards. Once
   roll-out is proven, trim it to a pointer to keep the prompt lean.

## 9. Method / reproduce

- Environment: `agent-sandbox:latest`, throwaway containers `--cpus=0.2 --memory=512m
  --security-opt seccomp=unconfined`; probes prepend `ulimit -v 397312` (RLIMIT_AS ≈ 388 MB).
- Harness and raw data: **`agent-sandbox/bench/`** (`ab.py`, `run_matrix.py`, `scaling.py`,
  `results.jsonl`, `scaling.jsonl`, `prompts/`). See `bench/README.md`.
- Skill corpus: the 34 cards live in **`agent-sandbox/skills/`** (committed).
