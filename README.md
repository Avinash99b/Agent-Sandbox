# Agent-Sandbox

A ChatGPT-style web app where an AI agent works on your files inside a small,
locked-down sandbox. Upload anything, tell the agent what to do, download the
result.

Built to run as **one container on 0.2 vCPU / 512 MB RAM** with persistent data
at `/data`: FastAPI + SQLite (WAL, FTS5) + React/Vite/TypeScript/Tailwind, every
tool call an async job, SSE streaming, and bubblewrap isolation with a documented
fallback.

![Chat with tool cards](agent-sandbox/docs/screenshots/chat.png)

## Repository layout

| Path | What it is |
|---|---|
| `agent-sandbox/` | The application: backend, frontend, Dockerfile, compose file, docs, tests. |
| `uploads/` | Security-review notes and probe scripts kept as working artifacts. |
| `nproc_test.py`, `threads_test.py` | Small runtime probes used while tuning job limits. |

Full architecture, API, storage layout, configuration reference and security
notes live in **[`agent-sandbox/README.md`](agent-sandbox/README.md)**.

## Deploy with Docker (recommended)

Prerequisites: Docker Engine 24+ with Compose v2, ~1 GB free disk, and a host
that allows unprivileged user namespaces (see [Sandbox isolation](#sandbox-isolation)).
Node and Python are **not** needed on the host — the image builds the frontend.

```bash
git clone git@github.com:Avinash99b/Agent-Sandbox.git
cd Agent-Sandbox/agent-sandbox
cp .env.example .env
$EDITOR .env                 # fill in the required variables below
docker compose up -d --build
```

Then open <http://localhost:8000> and log in with your `AUTH_TOKEN`.

The container is configured for the documented budget in `docker-compose.yml`
(`cpus: 0.2`, `mem_limit: 512m`, `memswap_limit: 512m`), publishes port `8000`,
and keeps all state in the `agent_data` volume mounted at `/data`.

### Required environment variables

| Variable | Example | Notes |
|---|---|---|
| `OPENAI_BASE` | `https://api.openai.com/v1` | Any OpenAI-compatible endpoint (OpenAI, OpenRouter, local server). |
| `OPENAI_KEY` | `sk-...` | Server-side only; never sent to the browser or jobs. Unset → demo mode. |
| `MODEL_NAME` | `gpt-4.1` | Must support tool calling. |
| `BASE_URL` | `http://localhost:8000` | Public URL. `https://` enables `Secure` cookies. |
| `AUTH_TOKEN` | 32+ random chars | Shared login token. **The app refuses to start with anything shorter.** |

Generate a token with:

```bash
openssl rand -hex 16
```

Optional settings (`MAX_CONCURRENT_JOBS`, `MAX_UPLOAD_MB`,
`ALLOW_SANDBOX_NETWORK`, `MEM_WATCHDOG_MB`, `TRUST_PROXY_HEADERS`, …) are listed
in the [configuration table](agent-sandbox/README.md#configuration).

`.env` is gitignored — never commit real keys.

### Operations

```bash
docker compose ps                          # status + health
docker compose logs -f agent-sandbox       # logs
curl -fsS http://127.0.0.1:8000/api/health # {"ok":true,"sandbox":"bwrap"}
docker compose up -d --build               # rebuild after code changes
docker compose down                        # stop (the volume is kept)
```

To change ports or add a reverse proxy, edit `docker-compose.yml` or add a
`docker-compose.override.yml`; keep the memory/CPU limits in place — the job
watchdog derives its budget from the container limit.

### HTTPS / reverse proxy

Terminate TLS in front of the app and set:

```dotenv
BASE_URL=https://sandbox.example.com
TRUST_PROXY_HEADERS=1   # only if the proxy is one you control
```

Caddy example:

```caddyfile
sandbox.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

For nginx, disable response buffering on `/api/chats/` so SSE streams stay live
(`proxy_buffering off;`). Without `TRUST_PROXY_HEADERS=1` the app ignores
`X-Forwarded-For`, which is the safe default for direct exposure.

### Sandbox isolation

Agent shell jobs run under **bubblewrap** (`--unshare-all`, read-only system
dirs, only the current chat workspace writable, fresh tmpfs). This requires
unprivileged user namespaces. If bwrap cannot create them, the app **refuses to
boot** rather than silently weakening isolation.

Docker already runs with `seccomp=unconfined` as required by bwrap. Some hosts
still block user namespaces — notably Ubuntu 24.04+, where AppArmor restricts
them by default:

```bash
# host-level, temporary until reboot
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
```

For development/CI only, you can accept reduced isolation instead:

```dotenv
ALLOW_WEAK_ISOLATION=1
```

Jobs then run as the app user with a scrubbed environment and rlimits, but can
read `/data` (all chats). The startup log warns loudly; do not use this for
untrusted users.

### No API key? Demo mode

Leave `OPENAI_KEY` empty and the app starts with a scripted demo agent driving
the *real* pipeline — sandboxed shell jobs, `present_file`, `/files`, downloads.
Set a key and restart for the real model.

## Local development (no Docker)

```bash
cd agent-sandbox
./dev.sh          # builds the SPA once, serves everything on :8000 (token: dev)
DEV=1 ./dev.sh    # Vite hot reload on :5173, API proxied to :8000
```

Requires Python 3.12+ and Node 20+; `dev.sh` creates `.venv` and installs
dependencies on first run. Set `AUTH_TOKEN`, `OPENAI_KEY` and `MODEL_NAME` in the
environment to override the defaults.

## Tests

```bash
cd agent-sandbox
./.venv/bin/python tests/smoke.py      # end-to-end: auth, upload, agent turn, jobs, SSE, files
./.venv/bin/python tests/security.py   # boot guard, traversal, symlink escape, rate limit, headers
./.venv/bin/python tests/ui.py         # browser checks (needs the demo server on :8000)
```

## Documentation

- [`agent-sandbox/README.md`](agent-sandbox/README.md) — features, API, storage, tools, limits.
- [`agent-sandbox/docs/SPEC.md`](agent-sandbox/docs/SPEC.md) — original specification.
- [`agent-sandbox/docs/REVIEW-RESPONSE.md`](agent-sandbox/docs/REVIEW-RESPONSE.md) — first security review responses.
- [`agent-sandbox/docs/REVIEW-RESPONSE-ROUND2.md`](agent-sandbox/docs/REVIEW-RESPONSE-ROUND2.md) — second-round responses.
- `uploads/` — raw review notes and probes referenced by those documents.