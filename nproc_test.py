import resource
import subprocess

def pre():
    resource.setrlimit(resource.RLIMIT_NPROC, (128, 128))

p = subprocess.run(
    ["/bin/bash", "-lc", "echo hi; python3 -c 'print(1)'"],
    preexec_fn=pre, capture_output=True, text=True,
)
print("rc", p.returncode)
print("out", p.stdout.strip())
print("err", p.stderr.strip()[:300])
