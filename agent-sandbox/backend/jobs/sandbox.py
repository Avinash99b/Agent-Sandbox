"""Sandbox command builder: bubblewrap when available, hard fallback otherwise.

The agent's shell never sees /data, other chats, or any app secret. When
bubblewrap is unavailable we degrade to an unprivileged process with a strict
scrubbed environment, rlimits and a chdir into the workspace -- weaker, and the
startup log says so loudly.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ..config import settings

log = logging.getLogger("sandbox.sandbox")

BWRAP_MODE: str = "unavailable"  # "bwrap" | "rlimit"
BWRAP_REASON: str = ""

# Everything the shell is allowed to keep. Nothing from the app's environment
# (OPENAI_KEY, AUTH_TOKEN, ...) is ever forwarded.
BASE_ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "TERM": "dumb",
    "PYTHONUNBUFFERED": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "PIP_NO_CACHE_DIR": "1",
    "HOME": "/workspace",
    # The absolute path of the workspace, valid in both modes: "/workspace" when
    # bubblewrap is active, the real directory when it is not. Scripts should use
    # this (or relative paths) instead of hardcoding "/workspace" -- the sandbox
    # only rewrites "/workspace" in shell *command text*, never inside files.
    "AGENT_WORKSPACE": "/workspace",
}

RO_BINDS = [
    "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32",
    "/etc/ssl", "/etc/localtime", "/etc/resolv.conf", "/etc/hosts",
    "/etc/passwd", "/etc/group", "/etc/nsswitch.conf", "/etc/fonts",
    "/etc/mime.types", "/etc/alternatives", "/etc/ImageMagick-6",
    "/etc/ImageMagick", "/etc/ghostscript", "/etc/tesseract",
    "/opt", "/run/systemd/resolve",
]


def _probe_command(exe: str, workspace: Path) -> list[str]:
    """The *real* argv shape, so a bwrap CLI change fails at boot, not per job."""
    argv = [exe, "--unshare-all", "--die-with-parent", "--new-session"]
    for p in RO_BINDS:
        if os.path.exists(p):
            argv += ["--ro-bind-try", p, p]
    argv += [
        "--proc", "/proc",
        "--dev", "/dev",
        "--size", str(settings.tmpfs_mb * 1024 * 1024),
        "--tmpfs", "/tmp",
        "--bind", str(workspace), "/workspace",
        "--chdir", "/workspace",
        "--clearenv",
        "--setenv", "PATH", BASE_ENV["PATH"],
        "--", "/bin/bash", "-lc", "true",
    ]
    return argv


def detect_bwrap() -> bool:
    """Probe bubblewrap for real: installed, namespaces allowed, argv accepted.

    `bwrap --version` is not enough -- argument-order regressions (e.g. `--size`
    after `--tmpfs`) only show up when the full command is actually executed.
    """
    global BWRAP_MODE, BWRAP_REASON
    exe = shutil.which("bwrap")
    if not exe:
        BWRAP_MODE, BWRAP_REASON = "rlimit", "bwrap not installed"
        return False
    import tempfile

    with tempfile.TemporaryDirectory(prefix="bwrap-probe-") as tmp:
        try:
            probe = subprocess.run(
                _probe_command(exe, Path(tmp)), capture_output=True, timeout=15
            )
        except Exception as exc:  # noqa: BLE001
            BWRAP_MODE, BWRAP_REASON = "rlimit", f"bwrap probe failed: {exc}"
            return False
    if probe.returncode != 0:
        tail = (probe.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        BWRAP_MODE = "rlimit"
        BWRAP_REASON = (
            "bwrap unusable (user namespaces blocked or argv rejected): "
            + (tail[-1] if tail else str(probe.returncode))
        )
        return False
    BWRAP_MODE, BWRAP_REASON = "bwrap", ""
    return True


def sandbox_status() -> dict:
    return {
        "mode": BWRAP_MODE,
        "network": settings.allow_sandbox_network,
        "reason": BWRAP_REASON,
    }


@dataclass
class CommandPlan:
    argv: list[str]
    env: dict[str, str]
    cwd: str
    isolated: bool


def _python_paths() -> list[str]:
    """Make the interpreter's own packages visible inside the sandbox."""
    paths: list[str] = []
    for p in {sys.prefix, sys.base_prefix}:
        if p and p not in ("/usr", "/usr/local") and not p.startswith("/usr/"):
            paths.append(p)
    # common interpreter roots
    for p in ("/usr/local", "/usr/local/lib"):
        if os.path.isdir(p):
            paths.append(p)
    out: list[str] = []
    for p in paths:
        if os.path.isdir(p) and p not in out:
            out.append(p)
    return out


def build_command(chat_id: str, workspace: Path, command: str, cwd: str | None = None) -> CommandPlan:
    """Build the argv/env for one shell job.

    bubblewrap mode: the workspace is bind-mounted at /workspace, so the model's
    `/workspace/...` paths work verbatim.
    fallback mode: there is no mount, so `/workspace` in the command text is
    rewritten to the real host directory and cwd is set there. Isolation is only
    env-scrubbing + rlimits, which the startup log calls out loudly.
    """
    env = dict(BASE_ENV)
    ws = Path(workspace)
    inner = (cwd or "/workspace")
    if inner.startswith("/workspace"):
        rel_inner = inner[len("/workspace"):].lstrip("/")
    else:
        rel_inner = inner.lstrip("/")

    if BWRAP_MODE == "bwrap":
        argv: list[str] = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session"]
        if settings.allow_sandbox_network:
            argv.append("--share-net")
        for p in RO_BINDS:
            if os.path.exists(p):
                argv += ["--ro-bind-try", p, p]
        for p in ("/etc/shadow", "/etc/sudoers"):
            if os.path.exists(p):
                argv += ["--ro-bind", "/dev/null", p]
        for p in _python_paths():
            argv += ["--ro-bind-try", p, p]
        argv += [
            "--proc", "/proc",
            "--dev", "/dev",
            # NB: --size applies to the *next* --tmpfs and must come first;
            # the other order makes bwrap try to exec `/tmp` ("Permission denied").
            "--size", str(settings.tmpfs_mb * 1024 * 1024),
            "--tmpfs", "/tmp",
            "--bind", str(ws), "/workspace",
            "--chdir", "/workspace" + (f"/{rel_inner}" if rel_inner else ""),
            "--clearenv",
        ]
        for k, v in env.items():
            argv += ["--setenv", k, v]
        argv += ["--", "/bin/bash", "-lc", command]
        return CommandPlan(argv=argv, env={}, cwd="/", isolated=True)

    # ---- fallback: no namespaces. Rewrite the sandbox root, scrub the env.
    ws_str = str(ws)
    rewritten = re.sub(r"(?<![\w/])/workspace(?![\w-])", ws_str, command)
    env["HOME"] = ws_str
    tmp = ws / ".tmp"
    tmp.mkdir(exist_ok=True)
    env["TMPDIR"] = str(tmp)
    env["AGENT_WORKSPACE"] = ws_str
    return CommandPlan(
        argv=["/bin/bash", "-lc", rewritten],
        env=env,
        cwd=str(ws / rel_inner) if rel_inner else ws_str,
        isolated=False,
    )


# RLIMIT_NPROC caps processes of the *real uid*, and threads count towards it.
# The app itself runs as that uid, so a cap here punishes the app rather than
# the job: with 159 threads live under the uid, a cap of 128 made every job die
# in preexec with "fork: Resource temporarily unavailable" (exit 254) -- this
# happened for real, intermittently, once the server had warmed up. NPROC is
# therefore *not* used; fork bombs are caught by watching the uid's thread count
# while the job runs (see `fork_guard` below and the poll loop in executors).
FORK_GUARD_HEADROOM = 64


def uid_threads() -> int:
    """Threads currently owned by our uid (the only thing NPROC would count)."""
    target = str(os.getuid())
    total = 0
    try:
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            uid = None
            count = 1
            try:
                with open(f"/proc/{entry.name}/status", encoding="utf-8") as fh:
                    for line in fh:
                        if line.startswith("Uid:"):
                            uid = line.split()[1]
                        elif line.startswith("Threads:"):
                            count = int(line.split()[1])
            except (OSError, ValueError):
                continue
            if uid == target:
                total += count
    except OSError:
        return 0
    return total


def fork_guard(baseline: int) -> bool:
    """True when the job created far more processes than the app had to begin with."""
    return uid_threads() > baseline + FORK_GUARD_HEADROOM


def _apply_rlimits(mem_mb: int, cpu_seconds: int) -> None:  # pragma: no cover - in child
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if mem_mb:
            cap = mem_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        resource.setrlimit(resource.RLIMIT_CPU, (max(1, cpu_seconds), max(1, cpu_seconds)))
        fsize = 2 * 1024 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
    except Exception:  # noqa: BLE001
        pass


def popen(plan: CommandPlan, log_files: tuple[Path, Path], mem_mb: int = 380, timeout: int = 900):
    """Start the job in its own session/process-group and return the Popen."""
    out, err = log_files
    out.parent.mkdir(parents=True, exist_ok=True)
    fo = open(out, "ab", buffering=0)
    fe = open(err, "ab", buffering=0)
    kwargs: dict = {
        "cwd": plan.cwd,
        "env": plan.env if plan.env else None,
        "stdin": subprocess.DEVNULL,
        "stdout": fo,
        "stderr": fe,
        "start_new_session": True,  # own process group -> whole-tree kill
    }
    # Rlimits apply in *both* modes: bubblewrap isolates the filesystem and the
    # process tree, but it does not cap memory, cpu, process count or file size,
    # so a `yes > big` or a fork bomb inside a "strong" sandbox could still take
    # the whole app down. bwrap passes its own rlimits through to the child.
    kwargs["preexec_fn"] = lambda: _apply_rlimits(mem_mb, max(30, timeout))
    proc = subprocess.Popen(plan.argv, **kwargs)  # noqa: S603
    proc._log_handles = (fo, fe)  # type: ignore[attr-defined]
    return proc
