#!/usr/bin/env python3
"""Run the A/B matrix (durable copy). numpy already has 3-rep data from the
prior session; this re-runs the video + moviepy correctness arms (N=2) after the
/tmp wipe."""
import json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
VARIANTS = ["P0_base", "P3_traps", "P4_integrated"]
TASKS = ["video", "moviepy"]
REPS = 2
OUT = os.path.join(HERE, "results.jsonl")

env = dict(os.environ, AB_CONTAINER=os.environ.get("AB_CONTAINER", "agent-probe"))
# build prompts once
subprocess.run([sys.executable, "-c",
                f"import sys; sys.path.insert(0,'{HERE}'); import ab; ab.build_prompts('{HERE}/prompts')"],
               check=True, env=env)
out = open(OUT, "w")
for task in TASKS:
    for v in VARIANTS:
        for rep in range(REPS):
            rid = f"{v}_{task}_{rep}"
            t0 = time.time()
            p = subprocess.run([sys.executable, os.path.join(HERE, "ab.py"), v, task, rid, "16"],
                               capture_output=True, text=True, env=env, timeout=1200)
            line = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
            try:
                rec = json.loads(line)
            except Exception:
                rec = {"variant": v, "task": task, "runid": rid, "ok": False, "error": (p.stderr or "")[-400:]}
            rec["wall_total"] = round(time.time() - t0, 1)
            out.write(json.dumps(rec) + "\n"); out.flush()
            print(f"[{rec.get('ok')}] {rid:26} calls={rec.get('tool_calls')} "
                  f"tok={rec.get('prompt_tokens')} wall={rec.get('wall_s')} reads={rec.get('skills_read')}", flush=True)
out.close()
print("MATRIX DONE")