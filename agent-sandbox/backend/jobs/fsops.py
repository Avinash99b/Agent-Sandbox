"""Directory-fd based workspace access (no path re-resolution, no TOCTOU).

The file tools run inside the app process, and a background shell job in the
sandbox can freely create, delete and *swap* directories inside the workspace
(it has a writable bind of exactly that tree). Any "check the path, then open
the path" sequence is therefore racy: between the `realpath` check and the
`open`, a component can be replaced by a symlink.

This module never re-resolves a path. It walks the requested relative path one
component at a time with `O_DIRECTORY | O_NOFOLLOW`, starting from the
workspace root, so

* symlinks are refused at every level, not just the leaf, and
* the file that is finally opened is the file that was validated — the walk and
  the I/O share the same directory fd.

`openat2(RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS)` would say the same thing in one
syscall; it needs Python 3.13's `os.open_relative`-style access, so this uses the
portable walk. The primitives are used by the read/write/present executors and by
the workspace helpers.
"""

from __future__ import annotations

import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .errors import PathError
from .paths import safe_name, workspace_dir

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _parts(rel: str | None) -> list[str]:
    """Split a model-supplied relative path into safe components."""
    raw = (rel or ".").strip().replace("\\", "/")
    # let the model talk about /workspace/... as the sandbox root
    raw = re.sub(r"^/workspace/?", "", raw).lstrip("/")
    if raw in {"", "."}:
        return []
    out: list[str] = []
    for part in raw.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            raise PathError(f"path escapes the workspace: {rel!r}")
        if "\x00" in part:
            raise PathError("invalid path")
        out.append(part)
    return out


def _open_dir(parent_fd: int, name: str) -> int:
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in (getattr(os, "ELOOP", 40), getattr(os, "ENOTDIR", 20)):
            raise PathError(f"refusing to follow a symlink or non-directory: {name!r}") from exc
        raise PathError(f"cannot enter {name!r}: {exc.strerror}") from exc


@contextmanager
def workspace_fd(chat_id: str) -> Iterator[int]:
    """An fd for the chat's workspace root (creating it if needed)."""
    ws = workspace_dir(chat_id)
    ws.mkdir(parents=True, exist_ok=True)
    fd = os.open(ws, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def dir_fd(chat_id: str, rel: str | None, create: bool = False) -> Iterator[tuple[int, list[str]]]:
    """Yield (fd, remaining components) for `rel`'s parent directory.

    With `create`, missing intermediate directories are created *without*
    following symlinks (`os.mkdir(..., dir_fd=...)`), so a swapped component is
    never traversed.
    """
    parts = _parts(rel)
    with workspace_fd(chat_id) as root:
        fd = root
        opened: list[int] = []
        try:
            for comp in parts[:-1]:
                if create:
                    try:
                        os.mkdir(comp, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass
                    except OSError as exc:
                        raise PathError(f"cannot create {comp!r}: {exc.strerror}") from exc
                fd = _open_dir(fd, comp)
                opened.append(fd)
            yield fd, parts[-1:]
        finally:
            for extra in opened:
                os.close(extra)


def resolve_dir(chat_id: str, rel: str | None, create: bool = False) -> Path:
    """Existence/symlink check for a *directory* argument (e.g. exec_shell cwd).

    Returns a real path for display; the caller must treat it as untrusted and
    re-enter it through `enter_dir` before use.
    """
    parts = _parts(rel)
    with workspace_fd(chat_id) as root:
        fd = root
        opened = []
        try:
            for comp in parts:
                fd = _open_dir(fd, comp)
                opened.append(fd)
            return Path(os.readlink(f"/proc/self/fd/{fd}"))
        finally:
            for extra in opened:
                os.close(extra)


def open_for_read(chat_id: str, rel: str | None) -> tuple[int, str]:
    """Open an existing regular file inside the workspace for reading.

    Returns (fd, basename). Raises PathError for escapes, symlinks, directories.
    """
    with dir_fd(chat_id, rel) as (parent, tail):
        if not tail:
            raise PathError("that path is the workspace root, not a file")
        name = tail[0]
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                         dir_fd=parent)
        except FileNotFoundError as exc:
            raise PathError(f"no such file: {rel!r}") from exc
        except OSError as exc:
            if exc.errno == getattr(os, "ELOOP", 40):
                raise PathError(f"refusing to read through a symlink: {rel!r}") from exc
            raise PathError(f"cannot open {rel!r}: {exc.strerror}") from exc
        st = os.fstat(fd)
        import stat as _stat

        if not _stat.S_ISREG(st.st_mode):
            os.close(fd)
            raise PathError(f"not a regular file: {rel!r}")
        return fd, name


def open_for_write(chat_id: str, rel: str | None, append: bool = False) -> tuple[int, str]:
    """Create/truncate a regular file inside the workspace; returns (fd, name)."""
    with dir_fd(chat_id, rel, create=True) as (parent, tail):
        if not tail:
            raise PathError("a file path is required")
        name = tail[0]
        flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        flags |= os.O_APPEND if append else os.O_TRUNC
        try:
            fd = os.open(name, flags, 0o644, dir_fd=parent)
        except OSError as exc:
            if exc.errno == getattr(os, "ELOOP", 40):
                raise PathError(
                    f"refusing to write through a symlink: {rel!r}"
                ) from exc
            raise PathError(f"cannot write {rel!r}: {exc.strerror}") from exc
        return fd, name


def copy_out(chat_id: str, rel: str | None, dest: Path) -> str:
    """Copy a workspace file to `dest`, reading through the validated fd only."""
    fd, name = open_for_read(chat_id, rel)
    try:
        with open(dest, "wb") as out:
            shutil.copyfileobj(os.fdopen(os.dup(fd), "rb"), out, length=1 << 20)
    finally:
        os.close(fd)
    return name


def stat_in_workspace(chat_id: str, rel: str | None) -> os.stat_result:
    fd, _ = open_for_read(chat_id, rel)
    try:
        return os.fstat(fd)
    finally:
        os.close(fd)


def file_path(chat_id: str, rel: str | None) -> Path:
    """The *display* path of a validated regular file (bookkeeping only).

    Validation is done through the fd walk; the returned path is never used to
    open anything, so it cannot be raced into an escape.
    """
    fd, _name = open_for_read(chat_id, rel)
    try:
        return Path(os.readlink(f"/proc/self/fd/{fd}"))
    finally:
        os.close(fd)


def safe_name_for(rel: str | None) -> str:
    return safe_name((rel or "").replace("\\", "/").split("/")[-1] or "file")
