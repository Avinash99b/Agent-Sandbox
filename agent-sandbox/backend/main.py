"""FastAPI app: API under /api/*, static SPA everywhere else."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .auth import check_token_policy
from .config import settings
from .db import init_db
from .jobs import sandbox
from .jobs.executors import run_job
from .jobs.manager import jobs
from .routes import auth_routes, chats, files

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("sandbox")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
CSP = (
    "default-src 'self'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-src 'self' blob:; "
    "object-src 'none'; base-uri 'none'; form-action 'self'"
)


def _configure_proxy_trust() -> None:
    """Block header-driven client addresses unless a proxy is explicitly trusted.

    uvicorn's ProxyHeadersMiddleware (on by default) trusts `127.0.0.1`, so any
    client that can reach the port directly could dictate its own "client ip" by
    sending X-Forwarded-For -- and that value is what the login rate limiter is
    keyed on. uvicorn reads FORWARDED_ALLOW_IPS when it builds its own Config, so
    the switch has to be in the environment before the server starts; setting an
    empty value makes it trust nobody and keep the real socket peer.
    """
    trusted = (os.environ.get("TRUST_PROXY_HEADERS") or "").strip().lower() in {
        "1", "true", "yes", "on",
    }
    if not trusted:
        os.environ["FORWARDED_ALLOW_IPS"] = ""


_configure_proxy_trust()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # A weak shared secret is brute-forceable by anything that shares the
    # network with this process (the sandbox can reach 127.0.0.1:8000).
    # `DEMO_MODE` is an explicit "this is a demo" switch; the demo *agent* being
    # selected just because no model is configured is not enough to accept a
    # weak secret, or the default docker-compose setup would never be checked.
    weak = check_token_policy(settings.auth_token)
    if weak and (settings.demo_mode or os.environ.get("ALLOW_WEAK_AUTH") == "1"):
        log.warning("CONFIG: %s (accepted because DEMO_MODE=1)", weak)
    elif weak:
        log.error("REFUSING TO START: %s", weak)
        raise RuntimeError(f"{weak} set AUTH_TOKEN to at least 32 random characters")
    init_db()
    sandbox.detect_bwrap()
    jobs.bind(run_job)
    jobs.start_watchdog()
    if sandbox.BWRAP_MODE == "bwrap":
        log.info("sandbox isolation: bubblewrap (namespaces + ro-bind system dirs)")
    elif settings.allow_weak_isolation:
        log.warning(
            "!!! WEAK ISOLATION !!! bubblewrap unavailable (%s) and ALLOW_WEAK_ISOLATION=1. "
            "Jobs run as the app's Unix user with a scrubbed env + rlimits: they can read "
            "/data (all chats) and the app source. Development only.",
            sandbox.BWRAP_REASON,
        )
    else:
        log.error(
            "REFUSING TO START: bubblewrap unusable (%s) and isolation cannot be guaranteed.\n"
            "  * install bubblewrap, or run the container with "
            "--security-opt seccomp=unconfined (see README), or\n"
            "  * set ALLOW_WEAK_ISOLATION=1 to accept the loss of isolation (dev/test only).",
            sandbox.BWRAP_REASON,
        )
        raise RuntimeError(
            f"sandbox isolation unavailable ({sandbox.BWRAP_REASON}); "
            "set ALLOW_WEAK_ISOLATION=1 to override"
        )
    log.info("data dir: %s · model: %s · demo=%s · concurrency=%s",
             settings.data_dir, settings.model_name, settings.demo, settings.max_concurrent_jobs)
    for w in settings._warnings:
        log.warning("CONFIG: %s", w)
    try:
        yield
    finally:
        await jobs.shutdown()


app = FastAPI(title="Agent-Sandbox", docs_url=None, redoc_url=None, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.base_url],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
)


@app.middleware("http")
async def harden(request: Request, call_next):
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if settings.frame_ancestors:
        # explicit opt-in (e.g. embedding behind a preview proxy)
        if "X-Frame-Options" in response.headers:
            del response.headers["X-Frame-Options"]
        response.headers["Content-Security-Policy"] = (
            CSP + f"; frame-ancestors {settings.frame_ancestors}"
        )
    elif not request.url.path.startswith("/api/"):
        response.headers.setdefault("Content-Security-Policy", CSP)
    return response


app.include_router(auth_routes.router)
app.include_router(chats.router)
app.include_router(files.router)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "internal error"}, status_code=500)


# ------------------------------------------------------------------ frontend

DIST = settings.frontend_dist
if DIST.exists() and (DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"detail": "not found"}, status_code=404)
    index = DIST / "index.html"
    if not index.exists():
        return PlainTextResponse(
            "Frontend build not found at "
            f"{DIST}.\n\nRun `cd frontend && npm install && npm run build` "
            "(or `npm run dev` for the Vite dev server), then restart.",
            status_code=503,
        )
    # Serve only files that really live inside DIST. `..`, encoded separators
    # and absolute paths are normalised away by resolve(); anything that
    # escapes falls through to index.html (same as any unknown SPA route).
    dist_real = DIST.resolve()
    try:
        target = (dist_real / full_path).resolve()
        inside = target == dist_real or target.is_relative_to(dist_real)
    except (OSError, ValueError):
        inside = False
    if full_path and inside and target.is_file():
        return FileResponse(target)
    return FileResponse(index)


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0",
                port=int(os.environ.get("PORT", "8000")), workers=1)
