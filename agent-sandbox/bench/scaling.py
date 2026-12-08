#!/usr/bin/env python3
"""Does more CPU/RAM help the sandbox? Run the box's known traps + two CPU-bound
workloads across container shapes.

Each config = one throwaway container with --cpus/--memory; probes run with
`ulimit -v <AS>` = what the app derives from MEM_WATCHDOG_MB (watchdog-32).
"""
import json, os, subprocess, time

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE = "agent-sandbox:latest"
RESULTS = os.path.join(HERE, "scaling.jsonl")

CONFIGS = [
    ("current 0.20cpu/512MB",  0.2,  512,  388),
    ("cpu-only 0.25cpu/512MB", 0.25, 512,  388),
    ("ram-only 0.20cpu/1GB",   0.2,  1024, 868),
    ("proposed 0.25cpu/1GB",   0.25, 1024, 868),
    ("0.50cpu/1GB",            0.5,  1024, 868),
    ("1.00cpu/1GB",            1.0,  1024, 868),
    ("1.00cpu/2GB",            1.0,  2048, 1868),
]
XP = "threads=1:lookahead_threads=1:sync-lookahead=0:sliced-threads=0:rc-lookahead=0"


def sh(c, as_mb, script, timeout=300):
    try:
        p = subprocess.run(["docker", "exec", c, "bash", "-lc", f"ulimit -v {as_mb*1024}; cd /tmp; {script}"],
                           capture_output=True, text=True, timeout=timeout)
        return (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return "TIMEOUT"


def timed(c, as_mb, script):
    return sh(c, as_mb, f't0=$(date +%s%N); {script}; t1=$(date +%s%N); echo "ms=$(( (t1-t0)/1000000 ))"')


def start(name, cpus, mem):
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--name", name, f"--cpus={cpus}", f"--memory={mem}m",
                    f"--memory-swap={mem}m", "--security-opt", "seccomp=unconfined",
                    "--tmpfs", "/tmp:size=384m", IMAGE, "sleep", "infinity"], capture_output=True, check=True)
    time.sleep(1.5)


def probe(c, cpus, mem, as_mb):
    start(c, cpus, mem); r = {}
    r["numpy_nopin"] = sh(c, as_mb, "python3 -c \"import numpy;print('OK',numpy.__version__)\"; echo rc=$?")
    r["pandas_nopin"] = sh(c, as_mb, "python3 -c \"import pandas;print('OK',pandas.__version__)\"; echo rc=$?")
    r["ff320_nostack"] = sh(c, as_mb, 'rm -f a.mp4; ffmpeg -hide_banner -loglevel error -f lavfi -i '
        '"testsrc=size=320x240:rate=10:duration=1" -c:v libx264 -y a.mp4 2>/dev/null; '
        'echo "rc=$? size=$(stat -c%s a.mp4 2>/dev/null||echo 0)"')
    r["ff640_nostack_nopin"] = sh(c, as_mb, 'rm -f b.mp4; ffmpeg -hide_banner -loglevel error -threads 1 '
        '-filter_threads 1 -f lavfi -i "testsrc=size=640x480:rate=10:duration=1" -c:v libx264 -preset veryfast '
        '-y b.mp4 2>/dev/null; echo "rc=$? size=$(stat -c%s b.mp4 2>/dev/null||echo 0)"')
    r["ff640_pins"] = timed(c, as_mb, 'rm -f c.mp4; ulimit -s 2048; ffmpeg -hide_banner -loglevel error '
        '-threads 1 -filter_threads 1 -filter_complex_threads 1 -f lavfi -i "testsrc=size=640x480:rate=10:duration=1" '
        f'-c:v libx264 -preset veryfast -crf 28 -x264-params "{XP}" -y c.mp4 2>/dev/null; '
        'echo "rc=$? size=$(stat -c%s c.mp4 2>/dev/null||echo 0)"')
    r["ff720_pins"] = timed(c, as_mb, 'rm -f d.mp4; ulimit -s 2048; ffmpeg -hide_banner -loglevel error '
        '-threads 1 -filter_threads 1 -filter_complex_threads 1 -f lavfi -i "testsrc=size=1280x720:rate=10:duration=1" '
        f'-c:v libx264 -preset veryfast -crf 28 -x264-params "{XP}" -y d.mp4 2>/dev/null; '
        'echo "rc=$? size=$(stat -c%s d.mp4 2>/dev/null||echo 0)"')
    r["cpu_loop"] = timed(c, as_mb, "python3 -c \"x=sum(i*i for i in range(4000000));print('sum_ok')\"")
    r["numpy_bench"] = timed(c, as_mb, "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -c \""
        "import numpy as np;a=np.random.rand(400,400);b=a@a;print('mv_ok')\"")
    subprocess.run(["docker", "rm", "-f", c], capture_output=True)
    return r


def main():
    out = open(RESULTS, "w")
    for i, (label, cpus, mem, as_mb) in enumerate(CONFIGS):
        print(f"\n===== {label} (cpus={cpus} mem={mem} AS={as_mb}) =====", flush=True)
        r = probe(f"sb-{i}", cpus, mem, as_mb)
        out.write(json.dumps({"label": label, "cpus": cpus, "mem_mb": mem, "as_mb": as_mb, **r}) + "\n")
        out.flush()
        for k, v in r.items():
            print(f"  {k}: {v}", flush=True)
    out.close(); print("SCALING DONE")


if __name__ == "__main__":
    main()