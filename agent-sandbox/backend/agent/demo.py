"""Scripted 'model' used when no OPENAI_KEY is configured (DEMO mode).

It is not a language model: it drives a real, visible tool sequence (inspect the
workspace -> build a markdown inventory -> present it) so the whole
upload/job/present/download pipeline can be exercised without credentials.
Every tool call it makes is a genuine sandboxed job.
"""

from __future__ import annotations

import asyncio

from .loop_types import StepResult


def _count_since_user(messages: list[dict]) -> int:
    n = 0
    for m in reversed(messages):
        if m["role"] == "user":
            break
        if m["role"] == "assistant":
            n += 1
    return n


def _last_user(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m["role"] == "user":
            return m.get("content") or ""
    return ""


class DemoClient:
    async def stream_step(self, messages: list[dict], on_delta) -> StepResult:
        result = StepResult()
        step = _count_since_user(messages)
        user_text = _last_user(messages)

        async def say(text: str) -> None:
            for i in range(0, len(text), 3):
                chunk = text[i : i + 3]
                result.content += chunk
                await on_delta(chunk)
                await asyncio.sleep(0.012)

        if step == 0:
            await say("I'll take a look at what's in the workspace first.\n")
            result.tool_calls.append({
                "id": "call_demo_1",
                "name": "exec_shell",
                "args": {"command": "ls -la /workspace && echo '---' && "
                                    "find /workspace -maxdepth 1 -type f -exec file -b {} \\; 2>/dev/null | head -20"},
            })
            return result

        if step == 1:
            await say("Now let me write a short inventory of these files as a markdown report.\n")
            result.tool_calls.append({
                "id": "call_demo_2",
                "name": "exec_shell",
                "args": {
                    "command": (
                        "python3 - <<'PY'\n"
                        "import os, datetime, pathlib\n"
                        "ws = pathlib.Path('/workspace')\n"
                        "files = sorted(p for p in ws.rglob('*') if p.is_file() and '.tmp' not in p.parts)\n"
                        "lines = ['# Workspace inventory', '',\n"
                        "         f'_generated {datetime.datetime.utcnow():%Y-%m-%d %H:%M} UTC by the demo agent_', '',\n"
                        "         '| file | size | modified |', '|---|---|---|']\n"
                        "for p in files:\n"
                        "    st = p.stat()\n"
                        "    lines.append(f'| `{p.relative_to(ws)}` | {st.st_size:,} B | '\n"
                        "                 f'{datetime.datetime.utcfromtimestamp(st.st_mtime):%Y-%m-%d %H:%M} |')\n"
                        "if not files:\n"
                        "    lines.append('| _(no files yet — upload one and try again)_ | | |')\n"
                        "lines += ['', '---', '', '## What the agent did', '',\n"
                        "           '1. Listed `/workspace` with `exec_shell`.',\n"
                        "           '2. Built this table with a Python heredoc job.',\n"
                        "           '3. Published the file with `present_file`.', '',\n"
                        "           '_Demo mode: the tools are real, the model is scripted._']\n"
                        "pathlib.Path('inventory.md').write_text('\\n'.join(lines) + '\\n')\n"
                        "print('wrote inventory.md', len(files), 'files')\n"
                        "PY"
                    )
                },
            })
            return result

        if step == 2:
            await say("Publishing the report so you can download it.\n")
            result.tool_calls.append({
                "id": "call_demo_3",
                "name": "present_file",
                "args": {"path": "inventory.md", "display_name": "workspace-inventory.md"},
            })
            return result

        summary = user_text.strip().replace("\n", " ")[:120]
        await say(
            "Done — **`workspace-inventory.md`** is ready in the panel below.\n\n"
            f"I inspected the workspace, built the table with real `exec_shell` jobs, "
            f"and published the result.\n\n> You asked: _{summary or 'nothing yet'}_\n\n"
            "**This is DEMO mode**: the tool pipeline is real (sandboxed shell, jobs, "
            "presented files), but the 'model' is a scripted stand-in. Set `OPENAI_KEY` "
            "and `MODEL_NAME` to let a real model drive the same tools — it can then do "
            "PDF↔Office conversion, OCR, video transcoding, and anything else the "
            "toolchain supports.\n"
        )
        return result
