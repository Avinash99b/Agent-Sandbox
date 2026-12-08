# mammoth — `import mammoth`

Convert Word `.docx` documents to clean semantic **HTML** or **Markdown** — ideal for extracting content from existing Word files.

| | |
|---|---|
| **Version** | 1.13.1 |
| **Import** | `import mammoth` |
| **Needs** | — |
| **Best for** | Turning `.docx` into HTML/Markdown for display or further parsing |

## Quick start
```python
import mammoth
print(mammoth.convert_to_html("c.docx").value)   # '<p>Hello</p>'
```
`<p>Hello</p>`

## Common tasks
- **From a path** — `mammoth.convert_to_html("doc.docx").value`
- **From an open file** — `mammoth.convert_to_html(open("doc.docx", "rb")).value`
- **From an in-memory buffer** — `mammoth.convert_to_html(io.BytesIO(data)).value`
- **Markdown instead of HTML** — `mammoth.convert_to_markdown("doc.docx").value`
- **Custom style mapping** — `mammoth.convert_to_html(f, style_map="p[style-name='Quote'] => blockquote").value`
- **Plain text only** — `mammoth.extract_raw_text("doc.docx").value`
- **Inspect warnings** — `result = mammoth.convert_to_html("doc.docx"); result.messages`
- **Post-process** — `result.value` is a plain HTML string; parse/rewrite it with `beautifulsoup4`/`lxml` if needed

```python
import mammoth
with open("report.docx", "rb") as f:
    result = mammoth.convert_to_html(f, style_map="p[style-name='Quote'] => blockquote")
print(result.value)                 # '<blockquote>Quoted line</blockquote>'
for m in result.messages:           # e.g. unrecognised style warnings
    print(m.type, m.message)

print(mammoth.convert_to_markdown("report.docx").value)   # markdown text
```

## End-to-end example
Build a `.docx` (with `python-docx`) and convert it — no external tools needed:
```python
import docx, mammoth
d = docx.Document()
d.add_heading("Title", 0)
d.add_paragraph("Hello")
d.save("c.docx")

print(mammoth.convert_to_html("c.docx").value)      # '<p>Title</p><p>Hello</p>'
print(mammoth.convert_to_markdown("c.docx").value)  # 'Title\n\nHello\n\n'
```
`'<p>Title</p><p>Hello</p>'` — headings become plain `<p>` here because the default Word style is not a recognised heading.

## Edge cases in this sandbox
- **`.docx` only.** mammoth does not read legacy `.doc`, `.odt`, or PDFs. For PDFs use `pymupdf`/`pdfplumber`; for `.odt` use `odfpy`.
- **No LibreOffice.** There is no converter binary, so you cannot render or produce PDFs here — mammoth only emits HTML/Markdown text.
- **Images are inlined.** Embedded images become base64 `data:image/...` URIs inside the HTML; this can bloat the output string, so be careful on image-heavy documents under the ~388 MB address-space cap.
- **HOME=/workspace.** Use relative paths or `$AGENT_WORKSPACE`; never hardcode `/workspace`. Write any extracted assets/output into the workspace.
- Pure-Python and streaming (reads the `.docx` zip) — no OpenBLAS thread pinning needed.

## Pitfalls
- **Raw `bytes` is not accepted.** `mammoth.convert_to_html(b"...")` raises `AttributeError: 'bytes' object has no attribute 'seek'`. Wrap bytes in `io.BytesIO(...)`, or pass a path/file object.
- `convert_to_html`/`convert_to_markdown` return a **result object**, not a string — take `.value`.
- The HTML is **semantic but unstyled** (no fonts, colours or exact layout); supply your own CSS if it is for display.
- Unrecognised Word styles are reported in `.messages` (as `warning` entries) and mapped to plain paragraphs — use `style_map` to override.
- Markdown output loses tables' styling and complex runs; use HTML when fidelity matters.

## See also
- `python-docx.md` — create/edit `.docx` documents
- `odfpy.md` — the ODF (`.odt`) counterpart
- `python-pptx.md` — PowerPoint sibling
