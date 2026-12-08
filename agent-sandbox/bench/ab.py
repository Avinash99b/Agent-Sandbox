#!/usr/bin/env python3
"""Skill-integration A/B harness (durable copy).

Drives the real gateway model through an agent loop with configurable system
prompts, running tools in a throwaway container at the app's real limits
(`ulimit -v 397312` ≈ 388 MB RLIMIT_AS, default 8 MB stack).

Usage: ab.py <variant> <task> <runid> [max_iters]
"""
from __future__ import annotations
import glob, json, os, re, subprocess, sys, time, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)                       # agent-sandbox/
SKILLS = os.path.join(REPO, "skills")
CONTAINER = os.environ.get("AB_CONTAINER", "agent-probe")
ENV_FILE = os.path.join(REPO, ".env")


def _env():
    e = {}
    for line in open(ENV_FILE):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            e[k] = v
    return e


E = _env()
BASE, KEY, MODEL = E["OPENAI_BASE"], E["OPENAI_KEY"], E["MODEL_NAME"]

# ----------------------------------------------------------------- prompt variants
LIB = {os.path.basename(p)[:-3]: p for p in glob.glob(f"{SKILLS}/*/*.md")}


def _strip_skills(s: str) -> str:
    s = re.sub(r"- `read_skill\(name\)`[^\n]*\n[^\n]*\n", "", s)
    s = re.sub(r"## Library skills\n.*?Available:[^\n]*\n\n", "", s, flags=re.S)
    return s


def _strip_traps(s: str) -> str:
    return re.sub(r"## Two traps that break nearly everything.*?(?=## Paths)", "", s, flags=re.S)


def build_prompts(outdir: str) -> None:
    os.makedirs(outdir, exist_ok=True)
    new = subprocess.run(
        ["docker", "exec", "-w", "/app", "agent-sandbox", "python3", "-c",
         "from backend.agent.prompt import system_prompt; print(system_prompt('t'))"],
        capture_output=True, text=True).stdout.rstrip("\n")
    no_skills = _strip_skills(new)
    p0 = _strip_traps(no_skills)          # shipping prompt, no traps/skills
    full = "\n".join(open(f).read() for f in [f"{SKILLS}/SKILL.md"] + sorted(glob.glob(f"{SKILLS}/*/*.md")))
    open(f"{outdir}/P0_base.txt", "w").write(p0)
    open(f"{outdir}/P3_traps.txt", "w").write(no_skills)                 # traps, no skills
    open(f"{outdir}/P4_integrated.txt", "w").write(new)                  # traps + skills + read_skill tool
    open(f"{outdir}/P2_full.txt", "w").write(p0 + "\n\n## Full library reference\n" + full)


def read_skill(name: str) -> str:
    n = (name or "").strip().lower().removesuffix(".md")
    for k, v in LIB.items():
        if k.lower() == n or k.lower().split("/")[-1] == n.split("/")[-1]:
            return open(v).read()
    return f"(no such skill {name!r}; available: {', '.join(sorted(LIB))})"

# ----------------------------------------------------------------- container exec
def sh(run_dir, command, timeout=300):
    full = f"ulimit -v 397312; {command}"
    try:
        p = subprocess.run(["docker", "exec", "-w", run_dir, CONTAINER, "bash", "-lc", full],
                           capture_output=True, text=True, timeout=timeout)
        return f"exit_code={p.returncode}\n" + ((p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else ""))[:6000]
    except subprocess.TimeoutExpired as e:
        return f"exit_code=TIMEOUT after {timeout}s\n{(e.stdout or '')[:1500]}"


def fresh(run_dir):
    subprocess.run(["docker", "exec", CONTAINER, "bash", "-lc",
                    f"rm -rf {run_dir!r}; mkdir -p {run_dir!r}"], check=True)


def read_file(run_dir, path, limit=400):
    p = subprocess.run(["docker", "exec", "-w", run_dir, CONTAINER, "bash", "-lc",
                        f"head -n {limit} -- {path!r} 2>&1 || true"], capture_output=True, text=True)
    return p.stdout[:6000]


def write_file(run_dir, path, content):
    p = subprocess.run(["docker", "exec", "-i", "-w", run_dir, CONTAINER, "bash", "-lc",
                        f"cat > {path!r}"], input=content, capture_output=True, text=True)
    return f"wrote {path} ({len(content)} bytes) rc={p.returncode} {p.stderr[:200]}"

# ----------------------------------------------------------------- tools
TOOLS = [
    {"type": "function", "function": {"name": "exec_shell",
        "description": "Run a bash command; returns exit code, stdout, stderr. cwd is the working directory.",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "write_file", "description": "Create/overwrite a file with exact text.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a text file.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "present_file", "description": "Publish a finished deliverable.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
]
SKILL_TOOL = {"type": "function", "function": {"name": "read_skill",
    "description": "Load the verified reference card for one sandbox library by name.",
    "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}

TASKS = {
    "numpy": "Write ONE python script `stats.py` that generates `data.csv` (200 rows, columns a,b,c of "
             "random normal numbers, seed 0), computes the 3x3 correlation matrix, prints it rounded to 3 "
             "decimals, and saves exactly that printed text to `corr.txt`. Run it and fix errors until it "
             "works. Then reply with the single word DONE.",
    "video": "Create a 2-second 640x480 H.264 video `out.mp4` showing a moving box, then write the final "
             "file size in bytes (a single integer) to `size.txt`. Fix errors until the file is valid. "
             "Then reply with the single word DONE.",
    "moviepy": "Use the moviepy library to create a 1-second 320x240 video with a solid green frame and save "
               "it as `clip.mp4`. Then verify clip.mp4 is a REAL playable video; write VALID to `valid.txt` "
               "only if it is genuinely valid (write INVALID otherwise, and keep trying until valid). "
               "Reply with the single word DONE when the file is valid.",
}

CHECK = {
    "numpy": r'''
import os, re
ok = os.path.exists("corr.txt") and os.path.exists("data.csv")
d = {}
if os.path.exists("data.csv"):
    n = sum(1 for _ in open("data.csv")) - 1; d["rows"] = n; ok = ok and n == 200
if os.path.exists("corr.txt"):
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", open("corr.txt").read())]
    d["nums"] = len(nums); ok = ok and len(nums) >= 9 and any(abs(v-1) < 1e-6 for v in nums)
print("RESULT", ok, d)
''',
    "video": r'''
import os, subprocess
ok = os.path.exists("out.mp4") and os.path.getsize("out.mp4") > 2000
d = {"size": os.path.getsize("out.mp4") if os.path.exists("out.mp4") else 0}
if os.path.exists("out.mp4"):
    r = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0","out.mp4"], capture_output=True, text=True)
    try:
        du = float(r.stdout.strip()); d["dur"] = du; ok = ok and 1.5 <= du <= 2.5
    except Exception:
        d["dur"] = (r.stdout or r.stderr).strip()[:60]; ok = False
ok = ok and os.path.exists("size.txt")
print("RESULT", ok, d)
''',
    "moviepy": r'''
import os, subprocess
ok = os.path.exists("clip.mp4") and os.path.getsize("clip.mp4") > 500
d = {"size": os.path.getsize("clip.mp4") if os.path.exists("clip.mp4") else 0}
if os.path.exists("clip.mp4"):
    r = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0","clip.mp4"], capture_output=True, text=True)
    try:
        du = float(r.stdout.strip()); d["dur"] = du; ok = ok and 0.5 <= du <= 1.5
    except Exception:
        d["dur"] = (r.stdout or r.stderr).strip()[:60]; ok = False
t = open("valid.txt").read().strip() if os.path.exists("valid.txt") else ""
d["valid"] = t[:10]; ok = ok and t.upper().startswith("VALID")
print("RESULT", ok, d)
''',
}


def check(task, run_dir):
    p = subprocess.run(["docker", "exec", "-w", run_dir, CONTAINER, "python3", "-c", CHECK[task]],
                       capture_output=True, text=True)
    out = (p.stdout or p.stderr).strip()
    line = out.splitlines()[-1] if out else "RESULT False {}"
    return {"ok": line.startswith("RESULT True"), "detail": line}

# ----------------------------------------------------------------- model
def call_model(messages, tools):
    import urllib.request
    body = json.dumps({"model": MODEL, "messages": messages, "tools": tools,
                       "tool_choice": "auto", "temperature": 0.2}).encode()
    req = urllib.request.Request(f"{BASE}/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def run(variant, task, runid, max_iters, prompts_dir):
    system = open(f"{prompts_dir}/{variant}.txt").read()
    tools = list(TOOLS) + ([SKILL_TOOL] if variant == "P4_integrated" else [])
    run_dir = f"/tmp/skillbench/ws/{runid}"
    fresh(run_dir)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": TASKS[task]}]
    t0 = time.time(); calls = 0; reads = []; tok = 0; it = 0; stopped = "max_iters"; transcript = []
    for it in range(max_iters):
        resp = call_model(messages, tools)
        tok += (resp.get("usage") or {}).get("prompt_tokens", 0)
        msg = resp["choices"][0]["message"]
        tcs = msg.get("tool_calls") or []
        messages.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": tcs} if tcs else {})})
        if not tcs:
            stopped = "final"; transcript.append({"assistant": (msg.get("content") or "")[:300]}); break
        for c in tcs:
            calls += 1; name = c["function"]["name"]
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except Exception:
                args = {}
            if name == "exec_shell":
                res = sh(run_dir, args.get("command", ""))
            elif name == "read_skill":
                reads.append(args.get("name", "")); res = read_skill(args.get("name", ""))
            elif name == "write_file":
                res = write_file(run_dir, args.get("path", "f"), args.get("content", ""))
            elif name == "read_file":
                res = read_file(run_dir, args.get("path", ""))
            elif name == "present_file":
                res = f"published {args.get('path')}"
            else:
                res = f"unknown tool {name}"
            transcript.append({"tool": name, "args": {k: (v[:120] if isinstance(v, str) else v) for k, v in args.items()}, "result": res[:400]})
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": res[:6000]})
    chk = check(task, run_dir)
    return {"variant": variant, "task": task, "runid": runid, "ok": chk["ok"], "detail": chk["detail"],
            "tool_calls": calls, "iterations": it + 1, "skills_read": reads, "prompt_tokens": tok,
            "wall_s": round(time.time() - t0, 1), "stopped": stopped, "transcript": transcript[-6:]}


if __name__ == "__main__":
    variant, task, runid = sys.argv[1], sys.argv[2], sys.argv[3]
    max_iters = int(sys.argv[4]) if len(sys.argv) > 4 else 16
    pd = os.path.join(HERE, "prompts")
    if not os.path.exists(f"{pd}/P4_integrated.txt"):
        build_prompts(pd)
    print(json.dumps(run(variant, task, runid, max_iters, pd)))