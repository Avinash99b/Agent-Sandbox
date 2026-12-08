# python-docx — `import docx`

Create, read and edit Word `.docx` (OOXML) documents: paragraphs, headings, tables, images and core properties.

| | |
|---|---|
| **Version** | 1.2.0 |
| **Import** | `import docx` |
| **Needs** | — (uses bundled `lxml`) |
| **Best for** | Generating or editing `.docx` from scratch |

## Quick start
```python
import docx
d = docx.Document()
d.add_heading("Title", 0)
d.add_paragraph("Hello")
t = d.add_table(rows=1, cols=2)
t.cell(0, 0).text = "A"
d.save("c.docx")
print([p.text for p in docx.Document("c.docx").paragraphs])   # ['Title', 'Hello']
```
`['Title', 'Hello']`

## Common tasks
- **Styled paragraph** — `d.add_paragraph("item", style="List Bullet")`; the style name is readable as `p.style.name`.
- **Headings by level** — `d.add_heading("H2", level=2)` (level `0` = Title style).
- **Bold / italic runs** — `r = p.add_run("bold"); r.bold = True`
- **Page break** — `d.add_page_break()`
- **Read every table** — `[[c.text for c in row.cells] for row in doc.tables[0].rows]`
- **Insert an image** — `d.add_picture("pic.png", width=docx.shared.Inches(1))` then `len(doc.inline_shapes)`
- **Document properties** — `d.core_properties.title = "T"` (also `.author`, `.subject`)
- **Styles / sections** — `doc.styles["Normal"]`, `doc.sections[0].page_width`
- **Units** — `docx.shared.Inches`, `Pt`, `Cm`, `Mm`

```python
import docx
d = docx.Document()
p = d.add_paragraph()
r = p.add_run("bold text"); r.bold = True
d.add_heading("Second", level=2)
d.add_page_break()
t = d.add_table(rows=2, cols=2)
t.cell(1, 1).text = "z"
d.core_properties.title = "Report"
d.save("out.docx")

out = docx.Document("out.docx")
print([pp.style.name for pp in out.paragraphs])     # ['Normal', 'Heading 2', 'Normal']
print(out.tables[0].cell(1, 1).text, out.core_properties.title)   # z Report
```

## Edge cases in this sandbox
- **No LibreOffice.** There is no `soffice`/`libreoffice` binary, so you **cannot** convert `.docx` → PDF or render it. Build PDFs directly with `reportlab`/`fpdf2`, or rasterise existing PDFs with `pymupdf`.
- **Memory (RLIMIT_AS ≈ 388 MB).** python-docx holds the whole document in RAM; keep documents modest (a few thousand paragraphs) and keep peak RSS < ~350 MB. Big embedded images dominate memory.
- **HOME=/workspace.** Write outputs with relative paths or under `$AGENT_WORKSPACE`; never hardcode `/workspace` in a script. Deliverables belong in the workspace, then publish with `present_file`.
- Reading legacy `.doc` (binary Word 97-2003) is **not** supported — only `.docx`.
- lxml imports are fine; no OpenBLAS thread pinning required for `docx` alone.

## Pitfalls
- `docx.Document()` with no argument creates an **empty** document (0 paragraphs) from the default template.
- `add_heading(text, level)` maps to built-in styles `Title` (level 0) and `Heading N`; don't invent style names unless they exist in `doc.styles`.
- Assigning `.text` on a paragraph or cell **replaces** its existing content (it clears prior runs); to add to existing text, append a run/paragraph instead.
- `d.save()` takes a path or file object; opening a saved file requires an explicit `docx.Document(path)`.
- Height/width arguments must be EMU-backed (`Inches`, `Pt`, `Cm`) — plain ints are interpreted as EMU.

## See also
- `mammoth.md` — convert `.docx` → HTML/markdown (best for reading existing Word files)
- `python-pptx.md` — the PowerPoint sibling
- `odfpy.md` — ODF `.odt` alternative
- `openpyxl.md` — `.xlsx` spreadsheets
