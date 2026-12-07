# Agent-Sandbox

A ChatGPT-style web app where an AI agent works on your files inside a tiny, locked-down sandbox. Upload anything, tell the agent what to do, download the result.

**Runtime target:** one container, **0.2 vCPU / 512 MB RAM**, persistent data mounted at `/data`.

---

## Table of contents

1. [What it does](#1-what-it-does)
2. [Architecture](#2-architecture)
3. [Resource budget (0.2 vCPU / 512 MB)](#3-resource-budget-02-vcpu--512-mb)
4. [Configuration](#4-configuration)
5. [Authentication](#5-authentication)
6. [Pages and UX](#6-pages-and-ux)
7. [Routing](#7-routing)
8. [Storage layout and sandbox isolation](#8-storage-layout-and-sandbox-isolation)
9. [Agent tools and the job system](#9-agent-tools-and-the-job-system)
10. [REST API](#10-rest-api)
11. [Bundled toolchain](#11-bundled-toolchain)
12. [Docker](#12-docker)
13. [Project structure](#13-project-structure)
14. [Security checklist](#14-security-checklist)
15. [Limits and failure behaviour](#15-limits-and-failure-behaviour)
16. [Roadmap](#16-roadmap)

---

## 1. What it does

- Chat UI that matches the ChatGPT layout: sidebar, streaming replies, attachments, tool-call cards.
- Upload **any** file type into a chat. The agent works on it inside that chat's private workspace.
- Agent has a shell, file tools, web search and a "present file" tool that publishes results for download.
- PDF tooling, the Python office stack (Word, Excel, PowerPoint, CSV, images, etc.) and **ffmpeg** are preinstalled, so the agent can convert between nearly any file types.
- Every tool call is an **async job**. Long-running work never blocks the chat.
- A `/files` page lists every file with download, delete and preview.

---

## 2. Architecture

```
Browser (React SPA)
   │  cookie / Bearer shared token
   ▼
┌───────────────────────── Container (0.2 vCPU / 512 MB) ─────────────────────────┐
│  FastAPI (single uvicorn worker)                                                 │
│   ├─ /api/*  → REST + SSE (chat streaming)                                       │
│   └─ /*      → static frontend build (SPA fallback to index.html)                │
│                                                                                  │
│  Agent loop ──► OpenAI-compatible endpoint (OPENAI_BASE)                         │
│       │                                                                          │
│       ▼                                                                          │
│  Job manager ──► spawns sandboxed processes (bubblewrap, per chat workspace)     │
│       │                                                                          │
│  SQLite (chats, messages, jobs, files index, FTS5)                               │
└──────────────────────────────────┬───────────────────────────────────────────────┘
                                   ▼
                              /data  (volume)
```

**Why these choices**

| Choice | Reason |
|---|---|
| Python + FastAPI | The agent's toolchain is Python; one runtime keeps RAM low. ~60–90 MB idle. |
| One worker, asyncio | 0.2 vCPU can't benefit from more workers. Async I/O handles streaming and job polling cheaply. |
| SQLite (WAL) + FTS5 | Zero extra process. FTS5 gives chat search for free. |
| SSE for streaming | Simpler and lighter than WebSockets, and works behind most proxies. |
| React + Vite + TypeScript + Tailwind | Static build served by the backend. No Node process at runtime. |

---

## 3. Resource budget (0.2 vCPU / 512 MB)

| Component | Approx. RAM |
|---|---|
| FastAPI + uvicorn + SQLite | 90–120 MB |
| Headroom for OS/page cache | ~60 MB |
| **Left for agent jobs** | **~330 MB** |

Rules the app enforces to survive on this budget:

- **Max 2 concurrent running jobs** (configurable). Extra jobs queue. Queued jobs count toward the 60 s grace window only once started.
- **Memory watchdog:** every 2 s, sum RSS of job process groups. Above ~420 MB total, the largest job is killed and its status becomes `killed_oom`.
- **ffmpeg** is always wrapped: `nice -n 10 ffmpeg -threads 1 ...`. The agent's system prompt tells it to prefer `-preset veryfast`, small resolutions and `-threads 1`.
- **Uploads and downloads are streamed to/from disk**, never buffered in RAM.
- **Tool output is truncated** to a tail (default 16 KB) in the model context. Full logs stay on disk.
- No LibreOffice by default (200–300 MB RAM when running). Office conversion uses Python libraries and Pandoc. See [Roadmap](#16-roadmap) for an opt-in.

---

## 4. Configuration

Required environment variables:

| Variable | Description |
|---|---|
| `OPENAI_BASE` | Base URL of the OpenAI-compatible API (e.g. `https://api.openai.com/v1`). |
| `OPENAI_KEY` | API key for that endpoint. |
| `MODEL_NAME` | Model used for the agent. Must support tool calling. |
| `BASE_URL` | Public URL of this app (e.g. `https://sandbox.example.com`). Used for cookie flags (`Secure` when `https`), CORS and absolute links. |
| `AUTH_TOKEN` | **Needed for the shared-token auth below.** Not in your original list, but there is nowhere else for the token to live. |

Optional (sensible defaults, none are required):

| Variable | Default | Description |
|---|---|---|
| `MAX_CONCURRENT_JOBS` | `2` | Parallel running jobs across the app. |
| `JOB_GRACE_SECONDS` | `60` | How long a tool call waits before returning a job id. |
| `MAX_UPLOAD_MB` | `0` (unlimited) | Per-file upload cap. Disk is the real limit. |
| `ALLOW_SANDBOX_NETWORK` | `true` | Whether `exec_shell` processes can reach the network (for `pip install`, downloads). |
| `DATA_DIR` | `/data` | Persistent root. |

---

## 5. Authentication

A single **shared token**. No user accounts.

- `/login` asks for the token. On success the server sets a cookie:
  `auth=<token>; HttpOnly; SameSite=Lax; Secure (if https); Path=/; Max-Age=2592000` (**30 days**).
- Every `/api` route accepts either the cookie **or** `Authorization: Bearer <token>`.
- Comparison uses constant-time equality. Failed logins are rate limited (5 per minute per IP).
- **File downloads** use the same token. The frontend fetches with `Authorization: Bearer` and streams the response to disk (native `fetch` + `ReadableStream`, with [StreamSaver.js](https://github.com/jimmywarting/StreamSaver.js) / File System Access API fallback), so large files never sit in browser memory.
- Logout clears the cookie and local state.

---

## 6. Pages and UX

### `/login`
- Centered card, single password-style field with show/hide, autofocus, Enter to submit.
- Clear inline error on a bad token, button spinner while checking.
- "Stay signed in for 30 days" is implicit and stated in small text.

### `/c/new` (and `/c/:chatId`)
Same layout as ChatGPT:

- **Composer** pinned to the bottom: auto-growing textarea, attach button, send/stop button.
  - `Enter` sends, `Shift+Enter` newline, `Esc` blurs, `Ctrl/Cmd+K` focuses chat search.
  - **Drag-and-drop anywhere**, paste from clipboard, multi-file select. Any file type.
  - Per-file upload chips with progress bars, cancel, and retry.
- **Message stream:** token-by-token via SSE, Markdown rendering with code blocks (copy button, syntax highlight), tables, math optional. Smooth autoscroll that stops when the user scrolls up, with a "Jump to latest" pill.
- **Tool-call cards** inline in the conversation:
  - Header: tool name + short summary (e.g. `exec_shell · ffmpeg -i in.mov …`).
  - Status chip: `running` (animated), `done`, `failed`, `killed`, `backgrounded (job_abc123)`.
  - Collapsible body with stdout/stderr (monospace, ANSI colours, "show full log").
  - For backgrounded jobs: live-updating status and a **Kill** button.
- **Presented files** appear as file cards under the message: icon, name, size, Download, Preview.
- Stop generation, regenerate last reply, edit last user message.
- Empty state with 3–4 example prompts ("Convert this docx to PDF", "Extract tables from this PDF to Excel", "Compress this video to under 20 MB").

### `/files`
Lists all files across chats.

```
┌──────────────────────────────────────────────────────────────────────┐
│ 📄 File Name.pdf                          [⬇ download] [🗑 delete] [👁 preview] │
│ 2.4 MB · PDF · Chat: "Invoice cleanup" · Presented · Dec 7, 2026     │
└──────────────────────────────────────────────────────────────────────┘
```

- Preview (👁) is shown **only** for `md`, `pdf`, `txt`, and images. It opens a side panel / modal (PDF via pdf.js, Markdown rendered and sanitised, images with zoom).
- Delete asks for confirmation (inline, with undo toast not possible since deletion is permanent, so the confirmation names the file).
- Filters: **All / Presented / Uploaded / Workspace**, sort by date, size or name, search by name, and a link back to the owning chat.
- Virtualised list so thousands of rows stay smooth on a phone.
- Totals header: file count and disk used.

### Sidebar
- "New chat" button at the top.
- **Search box** (FTS5 over titles and message text, debounced 250 ms, highlights matches).
- **Paginated chat list**, infinite scroll, cursor-based, grouped by Today / Yesterday / Previous 7 days / Older.
- Row actions: rename, delete.
- **File-manager icon at the bottom** navigates to `/files`.
- Collapsible; becomes a slide-over drawer on mobile.

### Global UX details
- Light and dark theme following the system, with a manual toggle.
- Fully responsive (mobile first), 44 px touch targets, safe-area insets.
- Keyboard accessible, visible focus rings, ARIA live region for streaming text, `prefers-reduced-motion` respected.
- Skeleton loaders (no layout jumps), toasts for errors, friendly offline/reconnect banner. The SSE stream auto-resumes from the last event id.
- Chat titles auto-generated from the first message.

---

## 7. Routing

| Path | Handled by |
|---|---|
| `/api/*` | Backend API |
| `/*` (everything else) | Frontend. Static files are served directly; unknown paths return `index.html` (SPA routing). |

---

## 8. Storage layout and sandbox isolation

```
/data
├── app.db                         # SQLite (WAL)
└── chat/
    └── {chat_id}/
        ├── workspace/             # agent's only visible directory; uploads land here
        ├── present/               # files published by present_file (downloadable)
        └── jobs/{job_id}/         # stdout.log, stderr.log, meta.json (host side, not visible to the agent)
```

**Uploads** go to `/data/chat/{chat_id}/workspace/`. Names are sanitised (no path separators, no leading dots, length-limited) and de-duplicated (`report (1).pdf`).

**The agent can only touch its workspace.** Isolation is layered:

1. **File tools (`read_file`, `write_file`, `append_file`, `present_file`)**: paths are resolved against the workspace with `realpath`; anything outside, including via `..` or symlinks, is rejected.
2. **`exec_shell`** runs inside **bubblewrap** (`bwrap`):
   - read-only bind of system dirs (`/usr`, `/lib`, `/bin`, `/etc` minimal),
   - **only** the chat's `workspace/` bind-mounted read-write, at `/workspace` (this is `cwd`),
   - fresh `/tmp` (tmpfs, capped), `/proc`, `/dev`,
   - `--unshare-all` (pid, ipc, uts, user), optionally `--share-net` when `ALLOW_SANDBOX_NETWORK=true`,
   - `--die-with-parent`, new session, own process group (so `kill_job` can kill the whole tree),
   - no access to `/data`, other chats, the app's env vars or secrets (`OPENAI_KEY` is never passed into jobs).
3. **Fallback** if `bwrap` is unavailable (user namespaces blocked by the host): jobs run as an unprivileged `agent` Unix user with `chdir` to the workspace, and `/data` is owned by the app user with mode `700`. Weaker, and the app logs a loud startup warning.

**`present_file`** copies a file from the workspace to `/data/chat/{chat_id}/present/` (never moves it, never follows symlinks). Only files in `present/` are served by the download endpoint.

Deleting a chat removes its whole `/data/chat/{chat_id}/` tree.

---

## 9. Agent tools and the job system

### Every tool is a job

No tool runs synchronously. When the model calls any tool:

1. The server creates a **job** (`job_id`, tool, args, status, timestamps).
2. The job starts (subject to the concurrency limit).
3. The server waits up to **60 seconds** (the grace period).
   - Finished within 60 s → the tool result contains the real output.
   - Still running → the model immediately receives:
     ```json
     { "status": "running", "job_id": "job_8f3a1c", "message": "Still running after 60s. Use get_job_info to check." }
     ```
4. The job keeps running in the background. The UI shows it live. The model can poll with `get_job_info` or stop it with `kill_job`.

Job states: `queued → running → done | failed | killed | killed_oom | lost` (`lost` = the server restarted while the job was running).

### Tool reference

| Tool | Parameters | Behaviour |
|---|---|---|
| `exec_shell` | `command` (string), `cwd?` (relative to workspace), `timeout_seconds?` | Runs `bash -lc` inside the sandbox. Returns exit code, stdout and stderr tails. |
| `read_file` | `path`, `offset?`, `limit?` | Reads text (line-ranged) or returns metadata for binary files. Output size-capped. |
| `write_file` | `path`, `content` | Creates or overwrites. Parent dirs auto-created. |
| `append_file` | `path`, `content` | Appends. Creates if missing. |
| `get_jobs` | `status?`, `limit?` | Lists jobs in this chat with id, tool, status, age. |
| `get_job_info` | `job_id`, `tail_lines?`, `wait_seconds?` (≤ 60) | Status, exit code, timing, stdout/stderr tails. `wait_seconds` blocks until the job finishes or the wait expires, so the model doesn't burn tokens polling. |
| `web_search` | `query` | Uses the search capability of the `OPENAI_BASE` endpoint (adapter in `backend/agent/search.py`, so it's a one-file swap if the endpoint differs). Returns snippets and URLs. |
| `present_file` | `path`, `display_name?` | Copies the file to `present/` and shows a download card in the chat. |
| `kill_job` | `job_id`, `forceKill` (bool) | `forceKill=false`: SIGTERM to the process group, escalating to SIGKILL after 5 s. `forceKill=true`: immediate SIGKILL of the whole group. Returns the final state. |

### Agent loop
- Standard OpenAI tool-calling loop against `OPENAI_BASE` with `MODEL_NAME`.
- Parallel tool calls are accepted and run as independent jobs.
- Max 40 tool iterations per user turn (guard against loops).
- Results sent back to the model are truncated, with a note on how to read more (`read_file` on a log, or `get_job_info` with `tail_lines`).
- The system prompt tells the agent: its workspace, installed tools, the 60 s rule, ffmpeg low-resource flags, to always `present_file` final deliverables, and that it cannot see outside `/workspace`.

---

## 10. REST API

All routes require auth except `POST /api/login`.

| Method & path | Purpose |
|---|---|
| `POST /api/login` | Body `{token}`. Sets 30-day cookie. |
| `POST /api/logout` | Clears cookie. |
| `GET /api/me` | Auth check for the SPA. |
| `GET /api/chats?cursor=&limit=&q=` | Paginated chats; `q` runs FTS search. |
| `POST /api/chats` | Create chat. |
| `PATCH /api/chats/:id` | Rename. |
| `DELETE /api/chats/:id` | Delete chat and all its files. |
| `GET /api/chats/:id/messages` | Message history incl. tool calls. |
| `POST /api/chats/:id/messages` | Send a user message (+ uploaded file ids). Returns a stream id. |
| `GET /api/chats/:id/stream` | SSE: tokens, tool-call events, job updates, presented files. Supports `Last-Event-ID` resume. |
| `POST /api/chats/:id/stop` | Stop the current generation. |
| `POST /api/chats/:id/upload` | Multipart, streamed to the workspace. Any file type. |
| `GET /api/chats/:id/jobs` · `GET /api/jobs/:id` · `POST /api/jobs/:id/kill` | Job inspection and control (`{forceKill}`). |
| `GET /api/files?scope=&q=&sort=&cursor=` | All files for the `/files` page. |
| `GET /api/files/:fileId/download` | Streamed download (supports `Range`). |
| `GET /api/files/:fileId/preview` | Inline serve for md/pdf/txt/image only. |
| `DELETE /api/files/:fileId` | Delete a file. |
| `GET /api/health` | Unauthenticated liveness probe (no data). |

---

## 11. Bundled toolchain

**System:** `ffmpeg` (required), `ffprobe`, `poppler-utils`, `qpdf`, `pandoc`, `imagemagick`, `ghostscript`, `tesseract-ocr` (English; more languages optional), common fonts, `zip/unzip/p7zip`, `git`, `curl`.

**Python libraries available to the agent:**

| Area | Libraries |
|---|---|
| PDF | `pypdf`, `pikepdf`, `pymupdf`, `pdfplumber`, `reportlab`, `pdf2image`, `ocrmypdf` |
| Word | `python-docx`, `docx2pdf`-free alternatives via `pandoc`, `mammoth` |
| Excel / CSV | `openpyxl`, `xlsxwriter`, `pandas`, `xlrd` |
| PowerPoint | `python-pptx` |
| Images | `Pillow`, `opencv-python-headless` |
| Data / text | `markdown`, `beautifulsoup4`, `lxml`, `PyYAML`, `tabulate`, `odfpy` |
| Media | `ffmpeg-python`, `pydub`, `moviepy` |

Typical conversions: docx/xlsx/pptx/html/md → PDF (via pandoc/reportlab/PyMuPDF), PDF → text/images/docx/xlsx tables, images ↔ PDF, video/audio transcoding, archives, CSV ↔ XLSX ↔ JSON.

Package installs inside the sandbox (`pip install --user`) persist only within that chat's workspace.

---

## 12. Docker

```dockerfile
# ---------- frontend build ----------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---------- runtime ----------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 DATA_DIR=/data
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg poppler-utils qpdf pandoc imagemagick ghostscript \
      tesseract-ocr bubblewrap zip unzip p7zip-full git curl fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1001 agent
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt
COPY backend/ ./backend
COPY --from=web /web/dist ./frontend_dist
VOLUME /data
EXPOSE 8000
# entrypoint starts uvicorn with forwarded_allow_ips="" so a client cannot
# set its own X-Forwarded-For address (the login rate limit is keyed on it)
CMD ["python", "-m", "backend.run"]
```

Run with the resource limits:

```bash
docker run -d --name agent-sandbox \
  --cpus 0.2 --memory 512m --memory-swap 512m \
  --security-opt seccomp=unconfined \   # lets bubblewrap create namespaces; see note
  -p 8000:8000 \
  -v agent_data:/data \
  -e OPENAI_BASE=https://api.openai.com/v1 \
  -e OPENAI_KEY=sk-... \
  -e MODEL_NAME=gpt-4.1 \
  -e BASE_URL=https://sandbox.example.com \
  -e AUTH_TOKEN=change-me-to-a-long-random-string \
  agent-sandbox
```

> **bubblewrap note:** it needs unprivileged user namespaces. Some hosts require `seccomp=unconfined` or `--cap-add SYS_ADMIN` (less ideal). If neither is possible, the app falls back to the Unix-user isolation described in [section 8](#8-storage-layout-and-sandbox-isolation). Check the startup log to see which mode is active.

Put a TLS reverse proxy (Caddy, Nginx, Cloudflare Tunnel) in front. Disable proxy response buffering for `/api/chats/*/stream` so SSE stays live.

---

## 13. Project structure

```
agent-sandbox/
├── backend/
│   ├── main.py              # FastAPI app, static mount, SPA fallback
│   ├── config.py            # env parsing/validation
│   ├── auth.py              # shared-token cookie/bearer
│   ├── db.py                # SQLite + FTS5 migrations
│   ├── routes/              # chats, messages, stream, files, jobs, auth
│   ├── agent/
│   │   ├── loop.py          # tool-calling loop, SSE events
│   │   ├── prompt.py        # system prompt
│   │   ├── search.py        # web_search adapter
│   │   └── tools.py         # tool schemas + dispatch
│   ├── jobs/
│   │   ├── manager.py       # queue, 60s grace, concurrency, watchdog
│   │   ├── sandbox.py       # bwrap command builder + fallback
│   │   └── paths.py         # workspace path guard
│   └── requirements.txt
├── frontend/
│   └── src/ (pages: Login, Chat, Files · components: Sidebar, Composer, ToolCard, FileRow, Preview)
├── Dockerfile
└── README.md
```

---

## 14. Security checklist

- [x] Shared token compared in constant time; login rate-limited; cookie `HttpOnly` + `SameSite=Lax` + `Secure` on https.
- [x] `OPENAI_KEY` and `AUTH_TOKEN` never enter job environments or logs.
- [x] Workspace confinement via bubblewrap, plus path guard on file tools (symlink-safe).
- [x] Download/preview endpoints serve only DB-registered files in `present/` (or the owner chat's workspace for the `/files` page), never raw user-supplied paths.
- [x] Previews: Markdown sanitised (DOMPurify), SVG served as an image (not inline HTML), `Content-Disposition` and `X-Content-Type-Options: nosniff` set.
- [x] Output size caps on logs and tool results.
- [x] Per-job process-group kill, memory watchdog and tmpfs cap.
- [x] Restrictive CSP and security headers on the frontend.

---

## 15. Limits and failure behaviour

| Situation | Behaviour |
|---|---|
| Job exceeds 60 s | Model gets `job_id`; job continues in the background. |
| Job exceeds `timeout_seconds` | Killed, status `failed (timeout)`. |
| Memory over budget | Largest job killed, status `killed_oom`, model told why. |
| Server restart | Running jobs become `lost`; chat history and files are intact. |
| LLM endpoint error / rate limit | Retried with backoff (3×), then an error bubble with a Retry button. |
| Client disconnects mid-stream | Generation continues server-side. Reloading the chat resumes the stream. |
| Disk full | Uploads rejected with a clear message; `/files` shows usage. |

---

## 16. Roadmap

- Optional LibreOffice profile (`--profile office`) for pixel-perfect docx/xlsx/pptx → PDF, for hosts with more RAM.
- Multiple users with separate tokens.
- Whisper/OCR languages as opt-in extras.
- Auto-wake: re-invoke the agent when a backgrounded job finishes.
- Zip-download of a whole chat's presented files.

---

## Quick start (local dev)

```bash
# backend
cd backend && pip install -r requirements.txt
export OPENAI_BASE=... OPENAI_KEY=... MODEL_NAME=... BASE_URL=http://localhost:8000 AUTH_TOKEN=dev DATA_DIR=./data
python -m backend.run   # or: uvicorn backend.main:app --reload --forwarded-allow-ips=""

# frontend
cd frontend && npm i && npm run dev   # proxies /api to :8000
```
