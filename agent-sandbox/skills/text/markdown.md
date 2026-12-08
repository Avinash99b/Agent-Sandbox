# Markdown — `import markdown`

Pure-Python converter from Markdown text to HTML (the "Python-Markdown" package).
Optional extensions enable tables, fenced code, a table of contents, syntax
highlighting, footnotes and more.

| | |
|---|---|
| **Version** | 3.11.4 |
| **Import** | `import markdown` |
| **Needs** | `pygments` 2.21.0 (only for the `codehilite` extension) |
| **Best for** | Markdown → HTML for docs, READMEs and HTML reports |

## Quick start
```python
import markdown
html = markdown.markdown("# Hi", extensions=["tables", "fenced_code", "toc"])
print(html)
```
→ `'<h1 id="hi">Hi</h1>'`

## Common tasks
- **Tables / fenced code are extensions** — they are **not** on by default:
```python
md = "| a | b |\n|---|---|\n| 1 | 2 |"
markdown.markdown(md)                          # stays literal inside a <p>…
markdown.markdown(md, extensions=["tables"])   # -> <table>…</table>
markdown.markdown("```py\nx=1\n```", extensions=["fenced_code"])
# -> '<pre><code class="language-py">x=1\n</code></pre>'
```
- **Table of contents + heading ids** — `toc` adds `id="…"` to headings; read
  `md.toc` after `convert`:
```python
md = markdown.Markdown(extensions=["toc"])
md.convert("# A\n\n## B\n")
print(md.toc)   # <div class="toc">… nested linked list …</div>
```
- **Syntax highlighting** — needs `fenced_code` **and** `codehilite` (pygments):
```python
markdown.markdown("```py\nx = 1\n```", extensions=["fenced_code", "codehilite"])
# <div class="codehilite"><pre>…<span class="n">x</span>…
```
- **Line breaks** — `nl2br` turns single newlines into `<br />`:
  `markdown.markdown("a\nb", extensions=["nl2br"])` → `'<p>a<br />\nb</p>'`
- **Other useful extensions** — `def_list`, `footnotes`, `sane_lists`,
  `meta` (strips a leading `Key: value` block), `md_in_html`.
- **Attributes** — `attr_list` on a heading: `# Hi {#top .cls}` →
  `<h1 class="cls" id="top">Hi</h1>`.
- **Reuse a configured converter** — build `markdown.Markdown(extensions=[...])`
  once, then call `.convert(text)` per document.
- **File helper** — `markdown.markdownFromFile(input="in.md", output="out.html",
  extensions=["tables"])`.

## Edge cases in this sandbox
- Pure Python, no threads, tiny memory — safe under the 388 MB `RLIMIT_AS` cap and
  the 0.2 vCPU quota; no `OPENBLAS_NUM_THREADS` pin needed.
- Write `.html` deliverables **under the workspace** (relative path or
  `$AGENT_WORKSPACE`); `/` is read-only except the workspace and the 64 MB `/tmp`.
- `markdownFromFile` uses the interpreter default encoding; the box sets
  `LANG=C.UTF-8`, so UTF-8 in/out works. Open files with `encoding="utf-8"`.
- Needs **no** system binary and **no** network.

## Pitfalls
- **Forgetting `extensions=` silently degrades input**: tables become
  `<p>| a | b |…</p>` and fences stay literal text.
- Output is **not sanitised** — raw HTML in the source passes through unchanged.
  Never render untrusted Markdown: `bleach`, `html5lib` and `markdownify` are
  **not installed**.
- `codehilite` alone does little; it needs `fenced_code` (or indented code blocks).
- `md.toc` is only populated **after** you call `md.convert(...)`.

## See also
- `beautifulsoup4.md` — post-process or extract from the generated HTML.
- `lxml.md` — parse/validate the HTML you emit.
- `tabulate.md` — build the GitHub-flavoured tables you feed to `markdown`.
