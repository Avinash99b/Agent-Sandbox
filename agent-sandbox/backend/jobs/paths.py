"""Workspace path guard + chat directory layout.

Every path that comes from the model (or the user) is resolved with realpath
and must stay inside the chat's workspace. Symlinks that escape are rejected.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from ..config import settings
from .errors import PathError


class PathError(PathError):  # noqa: F811  (keep `paths.PathError` working)
    """Deprecated alias: the canonical type lives in `jobs.errors`."""


# --------------------------------------------------------------- chat layout

def chat_root(chat_id: str) -> Path:
    if not re.fullmatch(r"chat_[0-9a-f]{8}", chat_id or ""):
        raise PathError("bad chat id")
    return settings.data_dir / "chat" / chat_id


def workspace_dir(chat_id: str) -> Path:
    return chat_root(chat_id) / "workspace"


def present_dir(chat_id: str) -> Path:
    return chat_root(chat_id) / "present"


def jobs_dir(chat_id: str) -> Path:
    return chat_root(chat_id) / "jobs"


def ensure_chat_dirs(chat_id: str) -> None:
    for p in (workspace_dir(chat_id), present_dir(chat_id), jobs_dir(chat_id)):
        p.mkdir(parents=True, exist_ok=True)


def remove_chat_dirs(chat_id: str) -> None:
    import shutil

    root = chat_root(chat_id)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------ name sanitising

_BAD = re.compile(r"[\x00-\x1f\x7f]")


def safe_name(name: str, fallback: str = "file") -> str:
    name = unicodedata.normalize("NFKC", name or "")
    name = name.replace("\\", "/").split("/")[-1]
    name = _BAD.sub("", name).strip()
    name = name.lstrip(".") or fallback
    name = name.replace(":", "-")
    if len(name) > 120:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 10:
            name = stem[: 120 - len(ext) - 1] + "." + ext
        else:
            name = name[:120]
    return name or fallback


def unique_name(directory: Path, name: str) -> str:
    """A name in `directory` that no existing file has.

    Check-then-use is fine here because callers immediately create the file with
    `O_CREAT | O_EXCL` (see `create_exclusive`); a loser of the race simply asks
    again. One worker means the window is theoretical, but the guard is cheap.
    """
    name = safe_name(name)
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    candidate, n = name, 1
    while (directory / candidate).exists():
        suffix = f" ({n})"
        candidate = f"{stem}{suffix}{'.' + ext if ext else ''}"
        n += 1
    return candidate


def create_exclusive(directory: Path, name: str) -> tuple[str, Path]:
    """Reserve `name` in `directory` atomically; returns the name actually taken."""
    for _ in range(16):
        candidate = unique_name(directory, name)
        try:
            fd = os.open(directory / candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            continue  # somebody else won; try the next suffix
        os.close(fd)
        return candidate, directory / candidate
    raise PathError("could not allocate a unique filename")


# ------------------------------------------------------------- path resolving

def _contained(real: str, ws_real: str) -> bool:
    return real == ws_real or real.startswith(ws_real + os.sep)


def resolve_in_workspace(chat_id: str, rel: str | None, must_exist: bool = False) -> Path:
    """Resolve `rel` inside the chat workspace, refusing any escape.

    Two things are checked, because either alone is not enough:

    * the *resolved* target (follows every symlink) must stay inside the
      workspace -- catches `..`, absolute paths and symlinked directories;
    * when the leaf exists and is itself a symlink, we refuse unless its target
      is still inside the workspace -- otherwise `write_file("link")` would
      open the link and clobber the file it points at (a leaf-symlink escape),
      because file tools run in the unsandboxed app process.

    The returned path is always inside the workspace; callers that create files
    additionally open with O_NOFOLLOW (see `safe_open`).
    """
    ws = workspace_dir(chat_id)
    ws.mkdir(parents=True, exist_ok=True)
    raw = (rel or ".").strip()
    if raw.startswith("/") or raw.startswith("~"):
        # allow the model to talk about /workspace/... by stripping the sandbox root
        raw = re.sub(r"^/workspace/?", "", raw)
    raw = raw.replace("\\", "/")
    if raw in {"", "."}:
        return ws

    ws_real = os.path.realpath(ws)
    target = ws / raw

    # 1) fully resolved target (symlinks, `..`, absolute components)
    target_real = os.path.realpath(target)
    if not _contained(target_real, ws_real):
        raise PathError(f"path escapes the workspace: {rel!r}")

    # 2) a symlink as the final component: refuse it outright when we are about
    #    to create/overwrite; for reads it is fine only if it stays inside.
    if os.path.islink(target):
        if not must_exist:
            raise PathError(
                f"refusing to write through a symlink ({rel!r}); "
                "write to the link target inside the workspace instead"
            )
        if not _contained(target_real, ws_real):
            raise PathError(f"symlink escapes the workspace: {rel!r}")

    if must_exist and not os.path.exists(target_real):
        raise PathError(f"no such file: {rel!r}")
    return Path(target_real)


def safe_open(path: Path, mode: str = "w", encoding: str = "utf-8"):
    """Open for writing without ever following a leaf symlink (TOCTOU-safe)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
    flags |= os.O_APPEND if "a" in mode else os.O_TRUNC
    fd = os.open(path, flags, 0o644)
    return os.fdopen(fd, mode, encoding=encoding)


def rel_to_workspace(chat_id: str, path: Path) -> str:
    try:
        return str(Path(os.path.realpath(path)).relative_to(os.path.realpath(workspace_dir(chat_id))))
    except ValueError:
        return path.name
