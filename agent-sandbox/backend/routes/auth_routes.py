"""Auth + health routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from ..auth import (
    clear_auth_cookie,
    extract_token,
    all_ips,
    clear_failures,
    note_failure,
    rate_limited,
    require_auth,
    set_auth_cookie,
    token_ok,
)
from ..config import settings
from ..jobs import sandbox
from ..jobs.manager import jobs

router = APIRouter()


class LoginBody(BaseModel):
    token: str = ""


@router.post("/api/login")
async def login(body: LoginBody, request: Request, response: Response):
    """Exchange the shared token for an HttpOnly cookie.

    Order matters: the *correct* token is always accepted, even when this client
    is already rate limited. Otherwise one stranger's guessing behind a shared
    proxy address would lock the owner out of their own instance, and the owner's
    only remedy would be a restart. A wrong guess still costs: it is counted, and
    once the window is full every wrong guess is refused unexamined.
    """
    ips = all_ips(request)
    supplied = body.token.strip()
    if token_ok(supplied) or (not supplied and token_ok(extract_token(request))):
        for ip in ips:
            clear_failures(ip)
        set_auth_cookie(response, settings.auth_token)
        return {"ok": True, "demo": settings.demo}

    if any(rate_limited(ip) for ip in ips):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
    for ip in ips:
        note_failure(ip)
    raise HTTPException(401, "That token is not right.")


@router.post("/api/logout")
async def logout(response: Response):
    clear_auth_cookie(response)
    return {"ok": True}


@router.get("/api/me")
async def me(request: Request, _: None = Depends(require_auth)):
    return {
        "ok": True,
        "demo": settings.demo,
        "model": settings.model_name if not settings.demo else "demo-agent",
        "sandbox": sandbox.sandbox_status(),
        "limits": {
            "max_concurrent_jobs": settings.max_concurrent_jobs,
            "job_grace_seconds": settings.job_grace_seconds,
            "max_upload_mb": settings.max_upload_mb,
        },
        "running_jobs": jobs.running_count(),
    }


@router.get("/api/health")
async def health():
    return {"ok": True, "sandbox": sandbox.BWRAP_MODE}
