"""Environment parsing / validation for Agent-Sandbox."""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("sandbox.config")


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        log.warning("Bad integer for %s=%r, using %s", name, raw, default)
        return default


@dataclass
class Settings:
    openai_base: str = "https://api.openai.com/v1"
    openai_key: str = ""
    model_name: str = "gpt-4.1"
    base_url: str = "http://localhost:8000"
    auth_token: str = ""
    data_dir: Path = Path("/data")
    max_concurrent_jobs: int = 2
    job_grace_seconds: int = 60
    max_upload_mb: int = 0
    allow_sandbox_network: bool = True
    frame_ancestors: str = ""
    allow_weak_isolation: bool = False
    demo_mode: bool = False
    job_timeout_default: int = 900
    max_tool_iterations: int = 80
    tool_output_tail_kb: int = 16
    mem_watchdog_mb: int = 420
    tmpfs_mb: int = 64
    frontend_dist: Path = Path(__file__).resolve().parent.parent / "frontend_dist"
    skills_dir: Path = Path(__file__).resolve().parent.parent / "skills"
    _warnings: list[str] = field(default_factory=list)

    @property
    def job_mem_budget_mb(self) -> int:
        """What jobs may use *in total*: the container limit minus the app itself.

        MEM_WATCHDOG_MB is the container's memory (512 in the documented setup);
        the app idles at ~90-120 MB, so the watchdog counts from 420 at the
        default even though the cgroup would OOM-kill us first.
        """
        reserve = max(96, self.mem_watchdog_mb // 5)
        return max(64, self.mem_watchdog_mb - reserve)

    @property
    def secure_cookies(self) -> bool:
        return self.base_url.lower().startswith("https://")

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_key) and bool(self.openai_base)

    @property
    def demo(self) -> bool:
        """No model configured -> run the deterministic demo agent."""
        return self.demo_mode or not self.openai_configured


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("DATA_DIR") or "/data")
    s = Settings(
        openai_base=(os.environ.get("OPENAI_BASE") or "https://api.openai.com/v1").rstrip("/"),
        openai_key=os.environ.get("OPENAI_KEY") or "",
        model_name=os.environ.get("MODEL_NAME") or "gpt-4.1",
        base_url=(os.environ.get("BASE_URL") or "http://localhost:8000").rstrip("/"),
        auth_token=os.environ.get("AUTH_TOKEN") or "",
        data_dir=data_dir,
        max_concurrent_jobs=max(1, _int("MAX_CONCURRENT_JOBS", 2)),
        job_grace_seconds=max(1, _int("JOB_GRACE_SECONDS", 60)),
        max_upload_mb=max(0, _int("MAX_UPLOAD_MB", 0)),
        allow_sandbox_network=_bool("ALLOW_SANDBOX_NETWORK", True),
        frame_ancestors=(os.environ.get("FRAME_ANCESTORS") or "").strip(),
        # refusing to boot without namespaces is the safe default; this is the
        # explicit "I know what I'm doing" switch (dev boxes, CI).
        allow_weak_isolation=_bool("ALLOW_WEAK_ISOLATION", False),
        demo_mode=os.environ.get("DEMO_MODE", "").strip().lower() in {"1", "true", "yes", "on"},
        job_timeout_default=max(5, _int("JOB_TIMEOUT_DEFAULT", 900)),
        max_tool_iterations=max(1, _int("MAX_TOOL_ITERATIONS", 80)),
        tool_output_tail_kb=max(1, _int("TOOL_OUTPUT_TAIL_KB", 16)),
        mem_watchdog_mb=max(64, _int("MEM_WATCHDOG_MB", 420)),
        tmpfs_mb=max(8, _int("SANDBOX_TMP_MB", 64)),
        frontend_dist=Path(
            os.environ.get("FRONTEND_DIST")
            or (Path(__file__).resolve().parent.parent / "frontend_dist")
        ),
        skills_dir=Path(
            os.environ.get("SKILLS_DIR")
            or (Path(__file__).resolve().parent.parent / "skills")
        ),
    )

    # Unknown token -> generate one and print it loudly (dev convenience).
    if not s.auth_token:
        s.auth_token = secrets.token_urlsafe(18)
        s._warnings.append(
            "AUTH_TOKEN was not set. Generated a one-off token for this process: "
            f"{s.auth_token}  (set AUTH_TOKEN to make it stable)"
        )

    if (os.environ.get("TRUST_PROXY_HEADERS") or "").strip().lower() in {"1", "true", "yes", "on"}:
        s._warnings.append("TRUST_PROXY_HEADERS=1: login rate limiting keys on X-Forwarded-For")

    if not s.openai_configured:
        s._warnings.append(
            "OPENAI_BASE/OPENAI_KEY not set -> DEMO AGENT enabled "
            "(real shell/file tools, scripted model). Set OPENAI_KEY + MODEL_NAME for the real agent."
        )

    return s


settings = load_settings()
