"""Tool schemas handed to the model (OpenAI tool-calling format)."""

from __future__ import annotations

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "exec_shell",
            "description": (
                "Run a bash command inside the sandbox. cwd is /workspace. "
                "Returns exit code, stdout and stderr. Long jobs return a job_id after 60s."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Bash command (bash -lc)."},
                    "cwd": {"type": "string", "description": "Relative subdirectory of /workspace."},
                    "timeout_seconds": {"type": "integer", "description": "Hard timeout, default 900."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file from the workspace, line-ranged. Binary files return metadata.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "offset": {"type": "integer", "description": "1-based first line."},
                    "limit": {"type": "integer", "description": "Max lines (<=5000)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a workspace file with exact text content.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_file",
            "description": "Append text to a workspace file (creates it if missing).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "present_file",
            "description": "Publish a finished deliverable so the user can download it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "display_name": {"type": "string"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_jobs",
            "description": "List jobs in this chat, newest first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_job_info",
            "description": "Status, exit code and log tails of a job. wait_seconds blocks until it finishes (<=60).",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "tail_lines": {"type": "integer"},
                    "wait_seconds": {"type": "integer"},
                },
                "required": ["job_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kill_job",
            "description": "Stop a running job. forceKill=true sends SIGKILL immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "forceKill": {"type": "boolean"},
                },
                "required": ["job_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for facts, documentation or downloads.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill",
            "description": (
                "Load the verified reference card for one library/tool in this sandbox "
                "(e.g. 'pymupdf', 'pandas', 'ffmpeg-python', 'python-docx', 'index'). Use it "
                "before scripting a conversion: the cards record the exact calls that work "
                "here plus the memory/thread traps. Load only the one or two you need."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Library name, e.g. 'pymupdf'."},
                },
                "required": ["name"],
            },
        },
    },
]

TOOL_NAMES = {t["function"]["name"] for t in TOOLS}
