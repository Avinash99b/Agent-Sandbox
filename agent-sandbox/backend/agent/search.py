"""web_search adapter — one file to swap if your endpoint differs.

1. If the OpenAI-compatible endpoint supports the Responses API `web_search`
   tool, that is used.
2. Otherwise it falls back to DuckDuckGo's HTML endpoint, parsed with the
   stdlib, so it needs no key and no extra dependency.
"""

from __future__ import annotations

import html
import json
import logging
import re
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from ..config import settings

log = logging.getLogger("sandbox.search")

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"


async def web_search(query: str, limit: int = 6) -> list[dict]:
    try:
        results = await _via_model_endpoint(query, limit)
        if results:
            return results
    except Exception as exc:  # noqa: BLE001
        log.info("model web_search unavailable (%s), falling back to ddg", exc)
    try:
        return await _via_ddg(query, limit)
    except Exception as exc:  # noqa: BLE001
        log.warning("ddg search failed: %s", exc)
        return [{"title": "search unavailable", "url": "", "snippet": str(exc)}]


async def _via_model_endpoint(query: str, limit: int) -> list[dict]:
    if not settings.openai_configured:
        return []
    payload = {
        "model": settings.model_name,
        "tools": [{"type": "web_search"}],
        "input": query,
    }
    async with httpx.AsyncClient(timeout=25) as client:
        resp = await client.post(
            f"{settings.openai_base}/responses",
            headers={"Authorization": f"Bearer {settings.openai_key}"},
            json=payload,
        )
    if resp.status_code >= 400:
        log.warning("model web_search returned HTTP %s", resp.status_code)
        return []
    data = resp.json()

    out: list[dict] = []
    seen: set[str] = set()

    def add(title: str | None, url: str | None, snippet: str | None) -> None:
        url = (url or "").strip()
        if not url or url in seen:
            return
        seen.add(url)
        out.append({
            "title": (title or "").strip()[:300],
            "url": url,
            "snippet": (snippet or "").strip()[:400],
        })

    for item in data.get("output", []) or []:
        kind = item.get("type")
        if kind == "message":
            # Native Responses API: citations are annotations on the text part.
            for part in item.get("content", []) or []:
                for ann in part.get("annotations", []) or []:
                    if ann.get("type") == "url_citation":
                        add(ann.get("title"), ann.get("url"), part.get("text"))
        elif kind == "function_call_output":
            # Proxies (e.g. OmniRoute) run web_search as a server-side function
            # and return the provider payload as a JSON string here.
            raw = item.get("output")
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except ValueError:
                    continue
            if not isinstance(raw, dict):
                continue
            for r in raw.get("results", []) or []:
                if isinstance(r, dict):
                    add(r.get("title"), r.get("url"), r.get("snippet") or r.get("content"))
        elif kind == "web_search_call":
            # ...and mirror the sources on the call item itself.
            action = item.get("action") or {}
            for src in action.get("sources", []) or []:
                if isinstance(src, dict):
                    add(src.get("title"), src.get("url"), src.get("caption") or src.get("snippet"))

    if not out:
        kinds = [i.get("type") for i in data.get("output", []) or []]
        log.warning(
            "model web_search returned no parseable results (output types: %s)",
            ", ".join(str(k) for k in kinds) or "none",
        )
    return out[:limit]


async def _via_ddg(query: str, limit: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        resp = await client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
    body = resp.text
    # 202 / a challenge page is an anti-bot response, not "zero matches" --
    # returning [] there would look like a successful empty search.
    if resp.status_code != 200:
        raise RuntimeError(f"ddg returned HTTP {resp.status_code}")
    blocks = re.findall(
        r'<a rel="nofollow" class="result__a" href="(.*?)".*?>(.*?)</a>.*?'
        r'(?:<a class="result__snippet".*?>(.*?)</a>|</div>)',
        body,
        flags=re.S,
    )
    if not blocks and re.search(r"anomaly|unusual traffic|challenge", body, re.I):
        raise RuntimeError("ddg served an anti-bot challenge")
    out: list[dict] = []
    for href, title, snippet in blocks:
        url = href
        if "uddg=" in url:
            qs = parse_qs(urlparse(url).query)
            url = unquote(qs.get("uddg", [url])[0])
        out.append({
            "title": _strip(title),
            "url": url,
            "snippet": _strip(snippet)[:400],
        })
        if len(out) >= limit:
            break
    return out


def _strip(raw: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", raw or "")).strip()
