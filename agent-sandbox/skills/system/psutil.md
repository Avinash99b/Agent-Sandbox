# psutil — `import psutil`

Cross-platform process and system monitoring (CPU, memory, disk, network,
processes), reading `/proc` and `/sys` on Linux.

| | |
|---|---|
| **Version** | 6.1.1 |
| **Import** | `import psutil` |
| **Needs** | — (reads `/proc` and `/sys`); **reports the HOST, not the cgroup limits** |
| **Best for** | measuring this process's RSS / CPU from inside a script |

## Quick start
```python
import psutil
print(psutil.Process().memory_info().rss)   # 14086144 (bytes)
print(psutil.virtual_memory().total)        # host RAM — NOT the 512 MB limit
print(psutil.cpu_count())                   # 12 → host cores, not the 0.2 vCPU quota
```

## Common tasks
- **This process's memory** — `psutil.Process().memory_info().rss` (bytes);
  also `.vms` and `.memory_percent()`.
- **CPU** — `psutil.cpu_count()` / `psutil.cpu_count(logical=False)`;
  `psutil.cpu_percent(interval=1)`; per-process
  `psutil.Process().cpu_percent(interval=1)`.
- **System memory / disk** — `psutil.virtual_memory()`
  (`.total/.available/.percent`), `psutil.swap_memory()`,
  `psutil.disk_usage("/workspace")`.
- **Processes** — `psutil.pids()`, `psutil.Process(pid).cmdline()`,
  `.memory_info()`, `.cpu_times()`; `psutil.boot_time()` for uptime.
- **Percent helper** — `psutil.Process().memory_percent()` (relative to **host**
  RAM — see pitfalls).

## Read the REAL cgroup limits (psutil cannot)
Inside the job, `virtual_memory()` and `cpu_count()` report the **host**
(≈14.5 GB / 12 cores), not this job's **512 MB RAM / 0.2 vCPU** cgroup. Read the
cgroup files directly:
```python
# Memory cap (bytes); the file may contain the literal string "max".
raw = open("/sys/fs/cgroup/memory.max").read().strip()
mem_limit = None if raw == "max" else int(raw)          # 536870912 = 512 MB
mem_now = int(open("/sys/fs/cgroup/memory.current").read())   # live bytes

# CPU quota: "<quota> <period>" or "max <period>".
q, period = open("/sys/fs/cgroup/cpu.max").read().split()
vcores = None if q == "max" else int(q) / int(period)   # 20000/100000 = 0.20
```
Verified in the box: `virtual_memory().total` ≈ 14.5 GB, `cpu_count()` = 12,
`memory.max` = `536870912`, `cpu.max` = `20000 100000`,
`disk_usage("/workspace").total` = `268435456` (the 256 MB tmpfs).

## Edge cases in this sandbox
- **Do not trust `virtual_memory().total` or `cpu_count()`** for sizing — they read
  the host. Use `/sys/fs/cgroup/memory.max` and `/sys/fs/cgroup/cpu.max` (above).
- `memory.max` / `cpu.max` can be the literal `max` (unlimited) — guard for it.
- The per-process hard cap is `RLIMIT_AS` ≈ **388 MB**; Python raises `MemoryError`
  at that point, before the 512 MB cgroup is reached. Keep peak RSS < ~350 MB.
- CPU is throttled to **0.2 vCPU**; `cpu_percent(interval=1)` still works but long
  CPU loops progress ~5× slower than a host core.
- `/tmp` is a 64 MB tmpfs and `/` is read-only — write reports under the workspace.

## Pitfalls
- `cpu_percent()` with **no** interval returns `0.0` on the first call (it needs a
  previous sample) — pass `interval=1` or call it twice.
- `.memory_percent()` is relative to **host** RAM, so it looks meaninglessly tiny
  under the cgroup; prefer raw `.rss` bytes.
- `virtual_memory()`, `swap_memory()` and `disk_usage("/")` describe the host /
  read-only root, not the sandbox view.
- psutil reports the host view even though the shell is confined by
  bubblewrap/rlimits.

## See also
- `../data/pandas.md` — monitor RSS while loading big frames (pair with the 388 MB cap).
- `../text/tabulate.md` — tabulate the metrics you collect.
- `../text/markdown.md` — write a small HTML/Markdown status report.
