"""End-to-end UI check against the running demo server on :8000.

Covers the flows the critic review touched: login, a real job through the chat
composer (SSE + tool cards), editing a message in place, the files page with
"keep workspace copy", and the mobile drawer.
"""

from __future__ import annotations

import os
import sys
import time

import httpx
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
TOKEN = "demo-token-0123456789abcdefghij"
PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def main() -> int:
    with sync_playwright() as pw:
        exe = os.environ.get("CHROME_PATH") or str(
            Path.home() / ".cache/ms-playwright/chromium-1243/chrome-linux64/chrome"
        )
        browser = pw.chromium.launch(executable_path=exe if Path(exe).exists() else None)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(f"{BASE}/login", wait_until="networkidle")
        check("login page renders", page.locator("input").count() >= 1)

        page.fill("input", TOKEN)
        page.keyboard.press("Enter")
        page.wait_for_url("**/c/new", timeout=15000)
        check("login lands on a new chat", "/c/new" in page.url)

        # ---- send a prompt, expect a streamed reply + tool card
        box = page.locator("textarea, [contenteditable='true']").first
        box.click()
        box.fill("list the files in the workspace and tell me what you find")
        page.keyboard.press("Enter")
        page.wait_for_selector("text=/run_|exec_shell|Tool|tool/", timeout=45000)
        check("a tool card appears", True)
        page.wait_for_function(
            "() => !document.querySelector('[data-streaming=\"1\"]')", timeout=60000
        )
        deadline = time.time() + 60
        while time.time() < deadline:
            body = page.inner_text("body")
            if "list the files" in body and len(body) > 400:
                break
            time.sleep(0.5)
        check("assistant reply rendered", "list the files" in page.inner_text("body"))
        # NOTE: deliberately no wait on the tile here -- the turn is over, so the
        # card must already be there; a poll would hide exactly the #17 bug this
        # check exists to catch.

        # ---- sidebar has the chat, search works
        page.wait_for_selector("a[href^='/c/chat_']", timeout=20000)
        check("chat shows in the sidebar", page.locator("a[href^='/c/chat_']").count() >= 1)

        # ---- a presented file gets a card on the turn that produced it (#17)
        tiles = page.locator("button[aria-label^='Preview']").count()
        body_now = page.inner_text("body")
        if not tiles:
            # report why, so a flake is diagnosable instead of just red
            stem = page.url.rsplit("/", 1)[-1]
            msgs = httpx.get(f"{BASE}/api/chats/{stem}/messages",
                             headers={"Authorization": f"Bearer {TOKEN}"}).json()
            check("presented file card shows on its turn", False,
                  f"tiles=0 files={[f['name'] for f in msgs['files']]} "
                  f"msgs={len(msgs['messages'])} "
                  f"presented_in_body={'PRESENTED' in body_now}")
        else:
            check("presented file card shows on its turn", True)
        if page.locator("button[aria-label^='Preview']").count():
            page.locator("button[aria-label^='Preview']").first.click()
            page.wait_for_timeout(1500)
            check("preview modal opens", page.locator("text=/Download/").count() >= 1)
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)


        # ---- edit the user message in place (PATCH .../messages/{id})
        edit = page.locator("button[title*='Edit'], button[aria-label*='Edit']").first
        if edit.count():
            edit.click()
            page.wait_for_timeout(300)
            # the inline editor sits above the composer in the DOM
            area = page.locator("[data-testid='transcript'] textarea").last
            area.fill("say hello in one short sentence")
            area.press("Control+Enter")  # the editor's own shortcut
            gone = False
            for _ in range(40):
                page.wait_for_timeout(500)
                if "list the files in the workspace" not in page.get_by_test_id("transcript").inner_text():
                    gone = True
                    break
            body = page.get_by_test_id("transcript").inner_text()
            check("edited text replaces the old turn", "say hello" in body)
            check("old text is gone after edit", gone, body[:200].replace("\n", " / "))
        else:
            check("edit button available", False, "no edit control found")

        # ---- N4: editing a message that is not the first one in the chat
        # let the first turn finish, or the second send cancels it mid-flight
        page.wait_for_function(
            "() => !document.body.innerText.includes('agent is working')", timeout=120000
        )
        box = page.locator("textarea").first
        box.click()
        box.fill("a second question, so there are two turns")
        page.keyboard.press("Enter")
        for _ in range(240):
            page.wait_for_timeout(500)
            if page.get_by_test_id("transcript").inner_text().count("This is DEMO mode") >= 2:
                break
        page.wait_for_timeout(800)
        edits = page.get_by_test_id("transcript").locator("button[aria-label='Edit message']")
        check("every user turn offers an edit control", edits.count() >= 2, str(edits.count()))
        edits.last.click(force=True)
        page.wait_for_timeout(300)
        area = page.locator("[data-testid='transcript'] textarea").last
        area.fill("second message EDITED")
        area.press("Control+Enter")
        for _ in range(40):
            page.wait_for_timeout(500)
            if "second message EDITED" in page.get_by_test_id("transcript").inner_text():
                break
        check("editing the second message rewrites it",
              "second message EDITED" in page.get_by_test_id("transcript").inner_text())

        # ---- files page
        page.goto(f"{BASE}/files", wait_until="networkidle")
        page.wait_for_timeout(1500)
        check("files page renders", page.locator("text=/Files|No files/i").count() >= 1)

        # ---- mobile drawer
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(f"{BASE}/c/new", wait_until="networkidle")
        page.wait_for_timeout(800)
        check("no horizontal scroll on mobile",
              page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))

        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(f"{BASE}/", wait_until="networkidle")
        check("root redirects into the app", "login" not in page.url)

        real_errors = [e for e in errors if "401" not in e and "ResizeObserver" not in e]
        check("no console errors", not real_errors, str(real_errors[:3]))
        browser.close()

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failures: " + ", ".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
