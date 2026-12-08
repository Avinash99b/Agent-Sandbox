# lxml — `import lxml` (`from lxml import etree, html`)

Fast C-backed XML/HTML parsing with XPath, plus streaming for large documents.

| | |
|---|---|
| **Version** | 6.2.1 |
| **Import** | `from lxml import etree, html` |
| **Needs** | — (bundles libxml2/libxslt); **`cssselect` is NOT installed** → XPath only |
| **Best for** | fast XPath extraction from XML/HTML, streaming huge files |

## Quick start
```python
from lxml import etree
r = etree.fromstring("<r><a>1</a></r>")
print(r.xpath("//a/text()"))        # ['1']
```

## Common tasks
- **HTML parsing** — `lxml.html.fromstring` is lenient, then use XPath:
```python
from lxml import html
h = html.fromstring('<p class="x">a</p><p>b</p>')
h.xpath('//p[@class="x"]/text()')   # ['a']
```
- **CSS selectors need the `cssselect` package, which is NOT installed** — use
  XPath instead. `.cssselect()` raises `ImportError`:
```python
from lxml import html
doc = html.fromstring("<div><p class='x'>hi</p></div>")
doc.xpath("//p[@class='x']/text()")   # ['hi']
# doc.cssselect("p.x")
# ImportError: cssselect does not seem to be installed.
```
- **Serialise** — `etree.tostring(r, pretty_print=True).decode()`:
  `'<r>\n  <a>1</a>\n</r>\n'`
- **Compiled XPath** — parse the expression once, reuse for speed:
```python
doc = etree.fromstring("<root><i>1</i><i>2</i></root>")
xp = etree.XPath("//i/text()")
xp(doc)                             # ['1', '2']
```
- **Streaming parse (big files)** — low memory:
```python
for event, elem in etree.iterparse("big.xml", events=("end",)):
    ...            # elem.clear() after handling to free memory
```
- **Read a file** — `etree.parse("f.xml").getroot()`, or `html.parse("f.html")`.
  For HTML from bytes use `etree.HTMLParser()` / `html.fromstring`.
- **Namespaces** — pass `namespaces={"x": "urn:..."}` to `.xpath()`, or match with
  `//*[local-name()="a"]`.

## Edge cases in this sandbox
- **No `cssselect` / no `html5lib`**: the `cssselect` package is **not installed**,
  so `lxml.html` supports **XPath only** — `h.cssselect("p.x")` raises
  `ImportError: cssselect does not seem to be installed.` Use
  `h.xpath("//p[@class='x']/text()")` instead. If you truly need CSS selectors,
  `pip install --user cssselect` persists in `$HOME=/workspace`; XPath is otherwise
  built in and complete.
- Feed **bytes** to `etree.fromstring` for XML (a `str` with an XML declaration can
  raise `ValueError`); use `html.fromstring` for real-world HTML.
- C-backed and frugal. `iterparse` + `elem.clear()` keeps peak RSS low, which
  matters under the 388 MB `RLIMIT_AS` cap.
- No external binary and no network needed.

## Pitfalls
- `etree.fromstring("")` raises `XMLSyntaxError`; pass
  `etree.XMLParser(recover=True)` for malformed XML.
- `//a/text()` returns only the **direct** text nodes; use `//a//text()` to include
  descendants' text.
- XPath **1.0 only** — no XPath 2/3 functions (`matches`, `lower-case`-as-function,
  etc.).
- `.cssselect()` and `lxml.cssselect` require the absent `cssselect` package — they
  are not "built in"; use XPath on the plain tree instead.

## See also
- `beautifulsoup4.md` — friendlier navigation on top of the same `lxml` parser.
- `markdown.md` — produce HTML to validate or post-process.
- `PyYAML.md` — a sibling when the XML is really configuration.
