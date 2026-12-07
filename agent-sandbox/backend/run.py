"""Entrypoint used by the Dockerfile / dev.sh.

`uvicorn backend.main:app` builds its own ProxyHeadersMiddleware around the
imported app; starting from here lets us construct that middleware explicitly so
X-Forwarded-For can never decide a client's identity unless a proxy is trusted.
"""

from __future__ import annotations

import os

import uvicorn

from .main import app


def main() -> None:
    trust = (os.environ.get("TRUST_PROXY_HEADERS") or "").strip().lower() in {
        "1", "true", "yes", "on",
    }
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        workers=1,
        proxy_headers=True,
        # "" -> trust nobody, keep the real socket peer for the rate limiter.
        # With a proxy, trust only the addresses the operator names (CIDRs are
        # accepted), never "*": compose publishes the port, so "*" would let a
        # direct client spoof its own address again.
        forwarded_allow_ips=(os.environ.get("TRUSTED_PROXIES") or "").strip() if trust else "",
        log_level=os.environ.get("LOG_LEVEL", "info"),
    )


if __name__ == "__main__":
    main()
