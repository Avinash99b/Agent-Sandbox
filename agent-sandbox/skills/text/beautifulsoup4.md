# beautifulsoup4 — `import bs4`

Forgiving, Pythonic HTML/XML parsing and tree navigation.

| | |
|---|---|
| **Version** | 4.15.0 |
| **Import** | `import bs4` |
| **Needs** | a parser: `lxml` (installed) or stdlib `html.parser`; `html5lib` is **not installed** |
| **Best for** | scraping / extracting data from messy real-world HTML |

## Quick start
```python
import bs4
soup = bs4.BeautifulSoup("<p class='x'>a</p>", "lxml")
print([p.text for p in soup.select("p.x")])   # ['a']
```

## Common tasks
- **Always pass a parser explicitly.** `"lxml"` is fast (C); `"html.parser"` is the
  stdlib fallback. Omitting it emits a warning and auto-picks one:
```python
bs4.BeautifulSoup(html)
# UserWarning: No parser was explicitly specified, so I'm using the best available…
bs4.BeautifulSoup(html, "html.parser")   # explicit, always available
```
- **CSS selectors** — `.select()` returns a list, `.select_one()` the first tag:
```python
soup.select("div#d a")        # every <a> under div#d
```
- **Search / navigate** — `.find("p")`, `.find_all("a")`, `.get("href")`,
  `.text` / `.get_text()`, `tag["class"]`, `tag.attrs`:
```python
s = bs4.BeautifulSoup("<div id=d><a href=/x>L</a></div>", "html.parser")
[a["href"] for a in s.find_all("a")]   # ['/x']
s.get_text()                           # 'L'
```
- **Pretty-print** — `print(soup.prettify())`.
- **Parse a file or bytes** — `bs4.BeautifulSoup(open("x.html", "rb"), "lxml")`.
- **Read from the web** — fetch with `urllib.request.urlopen` (network is slow in
  the box), then hand the bytes to `BeautifulSoup`.

## Edge cases in this sandbox
- `lxml` 6.2.1 is installed, so `"lxml"` (and `"xml"`) work; `html5lib` is **not**
  installed — only `lxml` and `html.parser` parsers are available. Requesting
  `"html5lib"` raises:
  `FeatureNotFound: Couldn't find a tree builder with the features you requested: html5lib`.
- bs4 + lxml are frugal; parsing normal pages is fine under the 388 MB `RLIMIT_AS`
  cap. For very large documents prefer `lxml.etree.iterparse` (streaming).
- Write extracted output under the workspace; `/` is read-only.

## Pitfalls
- Selectors containing `"` clash with `"…"` quoting — use single quotes:
  `soup.select("p.x")` is fine, but `soup.select_one('a[href="/x"]')` is safer.
- `.text` concatenates nested text with **no** separator; use `.get_text(" ")` when
  you need spacing between blocks.
- `.find()` returns `None` when nothing matches — guard before indexing.
- The stdlib `html.parser` is slower and less tolerant of broken markup than `lxml`.
- bs4 does **not** sanitise or validate; it happily parses malformed markup.

## See also
- `lxml.md` — the fast parser bs4 delegates to, plus XPath.
- `markdown.md` — generate HTML that bs4 can post-process.
- `tabulate.md` — turn extracted records into a rendered table.
