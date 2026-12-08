# bench — skill-integration evidence

Reproducible harnesses behind `SKILLS-INTEGRATION-REPORT.md`. Run from a machine
with Docker and the app image built (`agent-sandbox:latest`).

## Files

- `ab.py` — one A/B run: drives the gateway model through an agent loop with a chosen
  system prompt, executing tools in a throwaway container at the app's real limits
  (`ulimit -v 397312` ≈ 388 MB `RLIMIT_AS`, default 8 MB stack).
- `run_matrix.py` — runs the matrix (`AB_CONTAINER=agent-probe python3 run_matrix.py`),
  writing `results.jsonl`. Videos + moviepy correctness arms, 2 reps per cell.
- `scaling.py` — the CPU/RAM scaling study → `scaling.jsonl`.
- `prompts/` — the four system-prompt variants, rebuilt from the shipping prompt by
  `ab.build_prompts()` (P0 baseline, P3 +traps, P4 integrated, P2 full-injection).

## Setup

```bash
docker run -d --name agent-probe --cpus=0.2 --memory=512m --memory-swap=512m \
  --security-opt seccomp=unconfined --tmpfs /tmp:size=256m agent-sandbox:latest sleep infinity
export AB_CONTAINER=agent-probe
```

## Run

```bash
cd agent-sandbox/bench
AB_CONTAINER=agent-probe python3 run_matrix.py     # -> results.jsonl
python3 scaling.py                                 # -> scaling.jsonl (own containers)
```

Results are raw JSON lines (`variant`, `task`, `ok`, `tool_calls`, `prompt_tokens`,
`wall_s`, `skills_read`, `detail`).
