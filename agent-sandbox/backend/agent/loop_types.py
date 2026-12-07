"""Shared datatypes for the agent loop (kept separate to avoid import cycles)."""

from __future__ import annotations


class StepResult:
    def __init__(self) -> None:
        self.content: str = ""
        self.tool_calls: list[dict] = []
        self.finish_reason: str | None = None
