import os, subprocess, sys, tempfile, time, socket, shutil
from pathlib import Path
import urllib.request
from playwright.sync_api import sync_playwright

REPO = sys.argv[1]; PY = sys.argv[2]
data = tempfile.mkdtemp(prefix="probe-ui-")
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
env = {**os.environ, "DATA_DIR": data, "AUTH_TOKEN": "uitok", "BASE_URL": f"http://127.0.0.1:{port}",
       "DEMO_MODE": "1", "ALLOW_WEAK_ISOLATION": "1", "JOB_GRACE_SECONDS": "3", "PORT": str(port),
       "LOG_LEVEL": "error", "PYTHONPATH": REPO}
srv = subprocess.Popen([PY, "-m", "backend.run"], cwd=REPO, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = f"http://127.0.0.1:{port}"
try:
    for _ in range(100):
        try:
            if urllib.request.urlopen(base + "/api/health", timeout=1).status == 200: break
        except Exception: time.sleep(0.2)
    with sync_playwright() as pw:
        b = pw.chromium.launch(); page = b.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + "/login"); page.fill("input", "uitok"); page.keyboard.press("Enter")
        page.wait_for_url("**/c/new")
        def send(text, n_done):
            box = page.locator("textarea").first; box.click(); box.fill(text); page.keyboard.press("Enter")
            for _ in range(80):
                if page.get_by_test_id("transcript").inner_text().count("This is DEMO mode") >= n_done: break
                page.wait_for_timeout(500)
            page.wait_for_timeout(800)
        send("first message", 1)
        send("second message", 2)
        patches = []
        page.on("response", lambda r: patches.append((r.request.method, r.url.split("/api")[-1], r.status)) if r.request.method == "PATCH" else None)
        page.get_by_test_id("transcript").locator("button[aria-label='Edit message']").last.click(force=True)
        page.wait_for_timeout(300)
        area = page.locator("[data-testid='transcript'] textarea").last
        area.fill("second message EDITED"); area.press("Control+Enter")
        page.wait_for_timeout(2500)
        print("PATCH on the 2nd message of a chat (no page reload in between):", patches)
        page.get_by_test_id("transcript").screenshot(path=os.path.join(os.path.dirname(__file__), "edit_after_second.png"))
        txt = page.locator("[data-testid='toast'], [role='status'], [role='alert']").all_inner_texts()
        print("toasts:", txt)
        b.close()
finally:
    srv.terminate(); shutil.rmtree(data, ignore_errors=True)
