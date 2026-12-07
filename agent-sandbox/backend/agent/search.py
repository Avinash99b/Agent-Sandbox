"""web_search adapter — one file to swap if your endpoint differs.

1. If the OpenAI-compatible endpoint supports the Responses API `web_search`
   tool, that is used.
2. Otherwise it falls back to DuckDuckGo's HTML endpoint, parsed with the
   stdlib, so it needs no key and no extra dependency.
"""

from __future__ import annotations

import html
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
        return []
    data = resp.json()
    out: list[dict] = []
    for item in data.get("output", []) or []:
        if item.get("type") == "message":
            for part in item.get("content", []) or []:
                for ann in part.get("annotations", []) or []:
                    if ann.get("type") == "url_citation":
                        out.append({
                            "title": ann.get("title", ""),
                            "url": ann.get("url", ""),
                            "snippet": (part.get("text") or "")[:400],
                        })
    return out[:limit]


async def _via_ddg(query: str, limit: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        resp = await client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": UA},
        )
    body = resp.text
    blocks = re.findall(
        r'<a rel="nofollow" class="result__a" href="(.*?)".*?>(.*?)</a>.*?'
        r'(?:<a class="result__snippet".*?>(.*?)</a>|</div>)',
        body,
        flags=re.S,
    )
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
