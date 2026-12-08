"""Loader for the per-library reference cards shipped under `skills/`.

The cards are *not* pushed into the system prompt (the full set is ~38k tokens).
Instead the model sees a compact index and calls the `read_skill` tool, which
loads one card on demand. This keeps the always-on prompt small while still
letting the agent pull the exact trap/recipe it needs.

Only files that already live under `skills/` can be loaded, so the model cannot
use a skill name to escape the directory (traversal, absolute paths, symlinks).
"""

from __future__ import annotations

from pathlib import Path

from ..config import settings

# name (lower-cased stem) -> Path, built once from the shipped directory.
_SKILLS: dict[str, Path] | None = None


def _index() -> dict[str, Path]:
    global _SKILLS
    if _SKILLS is not None:
        return _SKILLS
    found: dict[str, Path] = {}
    root = Path(settings.skills_dir)
    if root.is_dir():
        for path in sorted(root.rglob("*.md")):
            found.setdefault(path.stem.lower(), path)
            # also let the category-qualified form resolve: "pdf/pymupdf"
            try:
                rel = path.relative_to(root).with_suffix("")
                found.setdefault(str(rel).lower(), path)
            except ValueError:
                pass
    # friendly aliases for the top-level index
    if (root / "SKILL.md").is_file():
        found.setdefault("index", root / "SKILL.md")
        found.setdefault("skill", root / "SKILL.md")
    _SKILLS = found
    return found


def available_skills() -> list[str]:
    """Canonical (simple) skill names, sorted — used in the prompt."""
    root = Path(settings.skills_dir)
    names = {p.stem for p in root.rglob("*.md")} if root.is_dir() else set()
    names.discard("SKILL")
    return sorted(names, key=str.lower)


def load_skill(name: str) -> tuple[bool, str]:
    """Return (found, text). `text` is the card, or a help message when missing."""
    key = (name or "").strip().lower().removesuffix(".md")
    path = _index().get(key)
    if path is None:
        # tolerate "pdf/pymupdf" given as "pymupdf"
        path = _index().get(key.split("/")[-1])
    if path is None:
        return False, ("unknown skill: " + (name or "")
                       + "\navailable: " + ", ".join(available_skills()))
    try:
        return True, path.read_text(encoding="utf-8")
    except OSError as exc:  # pragma: no cover - unreadable card is an env bug
        return False, f"could not read skill {name!r}: {exc}"
