# Agent-Sandbox

A ChatGPT-style web app where an AI agent works on your files inside a tiny,
locked-down sandbox. Upload anything, tell the agent what to do, download the
result.

**Runtime target:** one container, **0.2 vCPU / 512 MB RAM**, persistent data at `/data`.

This repository is the running implementation of the spec: FastAPI + SQLite (WAL,
FTS5) + React/Vite/TypeScript/Tailwind, every tool call an async job, SSE
streaming, bubblewrap isolation with a documented fallback.

---

## Screenshots

| Chat with tool cards | Presented file preview |
|---|---|
| ![chat](docs/screenshots/chat.png) | ![preview](docs/screenshots/preview.png) |

| /files | Dark theme |
|---|---|
| ![files](docs/screenshots/files.png) | ![dark](docs/screenshots/dark.png) |

| Login | Mobile |
|---|---|
| ![login](docs/screenshots/login.png) | ![mobile](docs/screenshots/mobile.png) |

See [`docs/REVIEW-RESPONSE.md`](docs/REVIEW-RESPONSE.md) and
[`docs/REVIEW-RESPONSE-ROUND2.md`](docs/REVIEW-RESPONSE-ROUND2.md) for the
point-by-point answers to the two security/correctness reviews (what was fixed,
what was re-classified, what was rejected as not reproducible).

---

## Quick start

### Docker (the real target)

```bash
cp .env.example .env        # set OPENAI_KEY, MODEL_NAME, AUTH_TOKEN, BASE_URL
docker compose up --build   # http://localhost:8000
```

### Local, no Docker

```bash
./dev.sh                    # builds the SPA once, serves everything on :8000
DEV=1 ./dev.sh              # Vite hot reload on :5173, API proxied to :8000
```

Default dev token is `dev` (`AUTH_TOKEN=...` to change it).

### Tests

```bash
./.venv/bin/python tests/smoke.py      # boots the app on a scratch dir, 37 end-to-end checks
./.venv/bin/python tests/security.py   # 30 checks: boot guard, traversal, symlink escape,
                                       # login rate limit, SSE cursor, headers, FTS on edit
./.venv/bin/python tests/ui.py         # 13 browser checks (needs the demo server on :8000)
```

`tests/security.py` boots the app through `backend.run` (the same entrypoint the
Dockerfile uses) so the checks exercise production behaviour, including the
pinned proxy-header handling described below.

### No API key? Demo mode.

If `OPENAI_KEY` is unset the app starts in **demo mode**: a scripted stand-in
model drives the *real* pipeline — sandboxed `exec_shell` jobs, `present_file`,
the `/files` page, downloads. It's enough to exercise everything end to end.
Set `OPENAI_KEY` + `MODEL_NAME` and restart to get the real agent.

---

## What you get

| Area | Implementation |
|---|---|
| **Login** | Single shared token, HttpOnly cookie (30 days, `SameSite=Lax`, `Secure` on https), Bearer also accepted, constant-time compare, 5 failed logins/min per IP. |
| **Chat** | Streaming markdown (sanitised with DOMPurify, syntax-tinted code blocks with copy), tool-call cards with live job status, backgrounded jobs with a Kill button, presented-file cards, stop / regenerate / edit-and-resend. |
| **Thinking mode** | Prefix a message with `/think` (default level `high`, or `/think:low\|medium\|high`) to send `reasoning_effort` for that turn; without the tag no reasoning hint is sent. |
| **Composer** | Auto-growing, Enter sends, Shift+Enter newline, Esc blurs, drag-drop anywhere, paste files, multi-select, per-file progress / cancel / retry. |
| **Sidebar** | FTS5 search (Ctrl/Cmd+K, 250 ms debounce, match snippets), cursor-paginated list grouped Today / Yesterday / Previous 7 days / Older, rename, delete, collapse, mobile drawer. |
| **/files** | All files across chats, filters (All / Presented / Uploaded / Workspace), sort by date/size/name, search, virtualised rows, preview for md/txt/csv/json/pdf/images/media, download (Range capable — streamed to disk with the File System Access API, blob fallback), delete with confirmation. Deleting a presented file asks whether to keep the workspace copy. |
| **Jobs** | `queued → running → done \| failed \| killed \| killed_oom \| lost`, max 2 concurrent, 60 s grace window, per-process-group kill (SIGTERM → SIGKILL), timeout kill, memory watchdog, full logs on disk with tapering in model context. |
| **Agent** | OpenAI tool-calling loop over `OPENAI_BASE`, streaming deltas, parallel tool calls as independent jobs, 80-iteration guard, **3 attempts with exponential backoff** on 429/5xx/network errors, auto chat titles. |
| **Sandbox** | bubblewrap (`--unshare-all`, ro-bind system dirs, only the chat workspace rw, fresh tmpfs, `--die-with-parent`); automatic fallback to scrubbed-env + rlimits with a loud startup warning. |
| **UX** | Light/dark/system theme, responsive down to 390 px with safe-area insets, keyboard accessible, `prefers-reduced-motion`, skeleton loaders, toasts, offline banner, SSE resume via `Last-Event-ID`. |

---

## Configuration

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `OPENAI_BASE` | yes* | `https://api.openai.com/v1` | OpenAI-compatible base URL |
| `OPENAI_KEY` | yes* | – | API key (*unset → demo mode) |
| `MODEL_NAME` | yes | `gpt-4.1` | model with tool calling |
| `BASE_URL` | yes | `http://localhost:8000` | public URL; drives cookie `Secure`, CORS |
| `AUTH_TOKEN` | yes | random per boot | shared access token |
| `MAX_CONCURRENT_JOBS` | no | `2` | parallel running jobs |
| `JOB_GRACE_SECONDS` | no | `60` | how long a tool call blocks before returning a `job_id` |
| `MAX_TOOL_ITERATIONS` | no | `80` | hard cap on model↔tool steps inside one turn (raise for long, multi-step builds) |
| `MAX_UPLOAD_MB` | no | `0` (unlimited) | per-file upload cap |
| `ALLOW_SANDBOX_NETWORK` | no | `true` | shell jobs may reach the network (`pip install`, downloads) |
| `ALLOW_WEAK_ISOLATION` | no | `false` | **the app refuses to boot** without usable bubblewrap. Set to `1` to accept scrubbed-env jobs instead (dev/CI only — jobs can then read `/data`). |
| `TRUST_PROXY_HEADERS` | no | `false` | believe `X-Forwarded-For` for the login rate limit. Only enable behind a proxy you control: by default uvicorn's proxy-header support is pinned off, so a client cannot choose the address it is rate-limited under. |
| `DATA_DIR` | no | `/data` | persistent root |
| `MEM_WATCHDOG_MB` | no | `420` | kill the largest job above this total RSS |
| `JOB_TIMEOUT_DEFAULT` | no | `900` | default `exec_shell` timeout (s) |
| `FRAME_ANCESTORS` | no | – | e.g. `https://*.example.com`: opt in to iframe embedding (removes `X-Frame-Options`). Leave unset for production. |

Health probe: `GET /api/health` (unauthenticated, no data).

---

## API

| Method & path | Purpose |
|---|---|
| `POST /api/login` · `POST /api/logout` · `GET /api/me` | auth |
| `GET /api/chats?cursor=&limit=&q=` · `POST /api/chats` · `PATCH /api/chats/:id` · `DELETE /api/chats/:id` | chats |
| `GET /api/chats/:id/messages` · `POST /api/chats/:id/messages` · `PATCH /api/chats/:id/messages/:msgId` (edit + re-run) · `POST /api/chats/:id/regenerate` · `POST /api/chats/:id/stop` | history + turns |
| `GET /api/chats/:id/stream` (SSE, `Last-Event-ID` resume) | tokens, tool calls, job updates, presented files |
| `POST /api/chats/:id/upload` | multipart, streamed to the workspace |
| `GET /api/chats/:id/workspace` | live workspace listing |
| `GET /api/chats/:id/jobs` · `GET /api/jobs/:id` · `POST /api/jobs/:id/kill` | job inspection / control |
| `GET /api/files?scope=&q=&sort=&cursor=&sync=` · `GET /api/files/:id/download` · `GET /api/files/:id/preview` · `DELETE /api/files/:id` | the `/files` surface |

SSE events: `message_start`, `delta`, `message_final`, `tool_call`,
`tool_result`, `job`, `file`, `files_changed`, `status`, `done`, `error`.

---

## Storage

```
/data
├── app.db                          # SQLite (WAL) + FTS5 index
└── chat/{chat_id}/
    ├── workspace/                  # the agent's only visible directory
    ├── present/                    # files published by present_file
    └── jobs/{job_id}/              # stdout.log, stderr.log, meta.json (host side)
```

Path rules: uploads are name-sanitised and de-duplicated (`report (1).pdf`);
file tools resolve through `realpath` and reject anything outside the workspace
(including symlink escapes); downloads/previews only ever serve DB-registered
paths under the owning chat root; `present_file` copies (never moves) and never
follows a symlink out of the workspace.

---

## Tools the agent gets

`exec_shell`, `read_file`, `write_file`, `append_file`, `present_file`,
`get_jobs`, `get_job_info` (with `wait_seconds` ≤ 60), `kill_job`, `web_search`.

Bundled toolchain: ffmpeg/ffprobe, poppler, qpdf, pandoc, imagemagick,
ghostscript, tesseract (eng), zip/7z, git, curl and the Python office stack
(pypdf, pikepdf, pymupdf, pdfplumber, reportlab, python-docx, openpyxl,
pandas, python-pptx, Pillow, opencv-headless, markdown, bs4, lxml, PyYAML,
tabulate, odfpy, ffmpeg-python, pydub).

---

## Project layout

```
backend/
  main.py            FastAPI app, security headers/CSP, static SPA fallback
  config.py          env parsing + validation + loud warnings
  auth.py            shared token, cookie/bearer, rate limiting
  db.py              SQLite schema, FTS5, helpers
  files_util.py      file indexing, mime/preview rules, path serving
  routes/            auth_routes, chats (incl. SSE), files
  agent/             loop.py, prompt.py, tools.py, search.py, demo.py
  jobs/              manager.py (queue/watchdog), sandbox.py (bwrap+fallback),
                     executors.py (tool implementations), paths.py (guards)
frontend/src/
  pages/             Login, Chat, Files
  components/        Sidebar, Composer, ToolCard, MessageView, FileCard, PreviewModal…
  lib/               api client, markdown/sanitiser/highlighter, theme
```

---

## Security notes

- `OPENAI_KEY` / `AUTH_TOKEN` never enter job environments or logs; jobs get a
  scrubbed env (`PATH`, `LANG`, `TERM`, `HOME`) and nothing else.
- bubblewrap mode bind-mounts **only** the chat workspace (rw) at `/workspace`;
  `/data`, other chats and `/etc/shadow` are not reachable. If bwrap can't
  create namespaces the app logs `!!! WEAK ISOLATION !!!` and falls back to
  env-scrubbing + rlimits — treat that host as untrusted and fix it.
- Model output is untrusted: markdown is sanitised, SVG is served as an image
  with `nosniff`, previews are content-type pinned, CSP is strict.
- The SPA catch-all resolves and bounds every path inside `dist/` — `..` and
  encoded separators cannot serve source, `.env` or the SQLite DB.
- File tools never follow a leaf symlink: writes use `O_NOFOLLOW`, and a
  symlink that resolves outside the workspace is rejected outright.
- Every job is its own process group: `kill_job` kills the whole tree.

---

## Implementation notes vs. the spec (`docs/SPEC.md`)

`docs/SPEC.md` is the original brief, kept verbatim. Where the implementation
differs, it is deliberate and listed here:

| Spec said | Built as | Why |
|---|---|---|
| Fallback sandbox runs jobs as an `agent` Unix user with `/data` at 0700 | fallback runs as the app user, and the app **refuses to boot** without bubblewrap unless `ALLOW_WEAK_ISOLATION=1` | a job running as the app user is *not* isolated from `/data`; refusing to start is honest, and production stays safe by default |
| Every tool call waits 60 s, retries LLM calls 3× with backoff | both implemented | — |
| Downloads streamed with StreamSaver.js | File System Access API (`showSaveFilePicker`) → `WritableStream`, blob fallback | no third-party dependency, same memory property on Chromium; Safari/Firefox fall back to a blob |
| PDF preview via pdf.js | the browser's native PDF viewer in an `<object>` | keeps the bundle at ~99 kB gzipped; native viewer is better on mobile |
| Sidebar search "highlights matches" | implemented (title + server snippet) | — |
| `moviepy` in the agent toolchain | included in `backend/requirements-agent.txt` | — |

## Known limits

- No LibreOffice (200–300 MB RAM). Office → PDF goes through pandoc / reportlab /
  PyMuPDF; pixel-perfect `.docx` rendering is a roadmap item.
- One uvicorn worker by design; concurrency comes from async I/O + at most 2 jobs.
- Start the server with `python -m backend.run` (what `dev.sh` and the Dockerfile
  do). It pins `forwarded_allow_ips=""`, so `X-Forwarded-For` never decides a
  client's identity unless you set `TRUST_PROXY_HEADERS=1`. If you run uvicorn
  yourself, pass `--forwarded-allow-ips=""` (or your proxy's address).
- PDF inline preview uses the browser's native viewer (no bundled pdf.js), which
  keeps the bundle ~100 kB gzipped.
- SQLite FTS5 search covers message bodies and titles.

## Roadmap

LibreOffice profile, multi-user tokens, extra OCR/Whisper languages, auto-wake
the agent when a backgrounded job finishes, zip-download of a chat's presented
files.
