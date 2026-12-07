"""How many threads does uid 1000 already own in this container?"""
import os
import pathlib
import threading


def uid_threads(uid: int) -> int:
    total = 0
    for st in pathlib.Path("/proc").iterdir():
        if not st.name.isdigit():
            continue
        try:
            status = (st / "status").read_text()
        except OSError:
            continue
        fields = dict(
            line.split(":", 1) for line in status.splitlines() if ":" in line
        )
        if int(fields.get("Uid", "0 0 0 0").split()[0]) != uid:
            continue
        total += int(fields.get("Threads", "1"))
    return total


uid = os.getuid()
print("window threads:", uid_threads(uid))
hold = [threading.Thread(target=lambda: threading.Event().wait(), daemon=True)
        for _ in range(140)]
for t in hold:
    t.start()
print("threads with 140 spare:", uid_threads(uid))
os.system("bash -lc 'echo spawn-ok' 2>&1 | tail -2")

import resource, subprocess
def pre():
    resource.setrlimit(resource.RLIMIT_NPROC, (128, 128))
p = subprocess.run(["/bin/bash","-lc","echo hi"], preexec_fn=pre,
                   capture_output=True, text=True)
print("rc", p.returncode, "err", p.stderr.strip()[:200])
