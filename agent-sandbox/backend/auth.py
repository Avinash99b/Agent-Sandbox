"""Shared-token auth: HttpOnly cookie or `Authorization: Bearer`."""

from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, Response

from .config import settings

COOKIE_NAME = "auth"
COOKIE_MAX_AGE = 30 * 24 * 3600

_failures: dict[str, deque[float]] = defaultdict(deque)
RATE_WINDOW = 60.0
RATE_MAX = 5            # wrong-token budget per window per client (any endpoint)
MAX_TRACKED_IPS = 4096
MIN_TOKEN_LEN = 32

# An authenticated request that arrives legitimately must not be punished for a
# stranger's guessing, so a correct token clears the budget. The limiter is
# therefore a *global* brake on wrong tokens per client, applied in
# `require_auth` and `/api/login` alike -- guessing on `/api/me` is exactly as
# expensive as guessing on `/api/login`.


# X-Forwarded-For is only believed when the operator says a proxy sets it;
# otherwise any client could rotate the header and dodge the login rate limit.
TRUST_PROXY = (os.environ.get("TRUST_PROXY_HEADERS") or "").strip().lower() in {
    "1", "true", "yes", "on"
}


def token_ok(candidate: str) -> bool:
    if not candidate:
        return False
    return hmac.compare_digest(candidate.encode(), settings.auth_token.encode())


def all_ips(request: Request) -> list[str]:
    """Buckets a failed login counts against.

    `request.client.host` is the authoritative client identity: with
    `--proxy-headers` behind a trusted proxy it is the real client, otherwise it
    is the socket peer (which a caller cannot forge). With
    `TRUST_PROXY_HEADERS=1` the X-Forwarded-For chain is counted as well, so one
    abusive address cannot hide behind a shared NAT by rotating the header.
    """
    ips = [socket_ip(request)]
    if TRUST_PROXY:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            for hop in (h.strip() for h in fwd.split(",")):
                if hop and hop not in ips:
                    ips.append(hop)
    return ips


def socket_ip(request: Request) -> str:
    """The address we actually see, regardless of any header the client sends."""
    return request.client.host if request.client else "unknown"


def rate_limited(ip: str) -> bool:
    q = _failures[ip]
    now = time.time()
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    return len(q) >= RATE_MAX


def note_failure(ip: str) -> None:
    if len(_failures) > MAX_TRACKED_IPS:
        # drop keys whose window has already expired
        now = time.time()
        for key in [k for k, q in _failures.items() if not q or now - q[-1] > RATE_WINDOW]:
            _failures.pop(key, None)
        if len(_failures) > MAX_TRACKED_IPS:  # still too many: forget everything
            _failures.clear()
    _failures[ip].append(time.time())


def clear_failures(ip: str) -> None:
    _failures.pop(ip, None)


def extract_token(request: Request) -> str:
    authz = request.headers.get("authorization") or ""
    if authz.lower().startswith("bearer "):
        return authz[7:].strip()
    return request.cookies.get(COOKIE_NAME, "")


def require_auth(request: Request) -> None:
    supplied = extract_token(request)
    if token_ok(supplied):
        for ip in all_ips(request):
            clear_failures(ip)   # a real session resets its own budget
        return
    ips = all_ips(request)
    if supplied and any(rate_limited(ip) for ip in ips):
        raise HTTPException(status_code=429, detail="Too many attempts. Wait a minute and try again.")
    if supplied:
        # count only actual guesses: an anonymous page load is not a guess
        for ip in ips:
            note_failure(ip)
    raise HTTPException(status_code=401, detail="Not authenticated")


def check_token_policy(token: str) -> str | None:
    """Refuse weak/placeholder tokens. Thin shared secret => brute-forceable."""
    if len(token) < MIN_TOKEN_LEN:
        return f"AUTH_TOKEN is too short ({len(token)} chars); use at least {MIN_TOKEN_LEN}."
    if token in {"change-me-to-a-long-random-string", "changeme", "token", "demo-token"}:
        return "AUTH_TOKEN is a placeholder value; set a real random token."
    return None


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")
