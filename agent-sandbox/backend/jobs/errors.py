"""Shared error types for the job layer (kept dependency-free to avoid cycles)."""

from __future__ import annotations


class PathError(ValueError):
    """A path argument tried to leave the chat workspace, or is unusable."""
