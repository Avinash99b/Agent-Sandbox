# odfpy — `from odf.opendocument import OpenDocumentText`

Read and write OpenDocument files (`.odt` text, `.ods` spreadsheet, `.odp` presentation) — the LibreOffice/OpenOffice format.

| | |
|---|---|
| **Version** | 1.4.1 |
| **Import** | `from odf.opendocument import OpenDocumentText` |
| **Needs** | — |
| **Best for** | Producing/reading ODF `.odt`/`.ods`/`.odp` (not Microsoft Office) |

## Quick start
```python
from odf.opendocument import OpenDocumentText
from odf.text import P
d = OpenDocumentText()
d.text.addElement(P(text="Hi"))
d.save("o", addsuffix=True)          # writes o.odt
```
Creates `o.odt` (the `addsuffix=True` appends the correct extension).

## Common tasks
- **Heading** — `from odf.text import H; d.text.addElement(H(outlinelevel=1, text="Head"))`
- **Inline span** — `from odf.text import Span; p.addElement(Span(text="bold-ish"))`
- **Table** — build with `odf.table`
  ```python
  from odf.table import Table, TableRow, TableCell
  t = Table(name="T")
  tr = TableRow(); tc = TableCell()
  tc.addElement(P(text="cell")); tr.addElement(tc); t.addElement(tr)
  d.text.addElement(t)
  ```
- **Save naming** — `d.save("out.odt")` writes exactly that name; `d.save("out", addsuffix=True)` becomes `out.odt`
- **Other documents** — `OpenDocumentSpreadsheet` (`.ods`), `OpenDocumentPresentation` (`.odp`)
- **Read back** — `from odf.opendocument import load; doc = load("o.odt")`

```python
from odf.opendocument import OpenDocumentText, load
from odf.text import P, H

d = OpenDocumentText()
d.text.addElement(H(outlinelevel=1, text="Head"))
d.text.addElement(P(text="Hi"))
d.save("doc", addsuffix=True)             # -> doc.odt

doc = load("doc.odt")
heads = doc.getElementsByType(H)
paras = doc.getElementsByType(P)
print(heads[0].firstChild.data, paras[0].firstChild.data)   # Head Hi
print([p.firstChild.data for p in paras])                   # ['Hi']
```

## Edge cases in this sandbox
- **ODF, not OOXML.** `.odt`/`.ods`/`.odp` are the OpenDocument format; for Microsoft formats use `python-docx`, `openpyxl`/`xlsxwriter`, or `python-pptx`.
- **No LibreOffice.** There is no `soffice`/`libreoffice`, so you cannot convert `.odt` → PDF or render it. Produce PDFs directly with `reportlab`/`fpdf2`.
- **Memory (RLIMIT_AS ≈ 388 MB).** odfpy builds the whole document tree in memory and then zips it on save; text documents are light (~a few KB) but many large tables raise RSS — keep peak < ~350 MB.
- **HOME=/workspace.** Use relative paths or `$AGENT_WORKSPACE`; never hardcode `/workspace`. Publish finished output with `present_file`.
- Pure-Python; no OpenBLAS thread pinning required.

## Pitfalls
- Add nodes to the right container: body text goes to `d.text` via `d.text.addElement(...)`.
- `save()` does **not** add an extension unless `addsuffix=True`; otherwise include `.odt` in the filename yourself.
- Reading: extracted elements are XML nodes — the string is `node.firstChild.data` (a `Text` node). Do not `from odf.text import Text` (it does not exist there).
- Get heading level with `heading.getAttribute("outlinelevel")`; a missing/`None` attribute means not set.
- `getElementsByType(P)` returns **all** paragraphs, including those nested inside table cells.
- ODF files are zip containers; embedded images/objects bloat them, and other suites open `.odt` with partial fidelity.

## See also
- `python-docx.md` — Word `.docx` (Microsoft OOXML)
- `python-pptx.md` — PowerPoint `.pptx`
- `mammoth.md` — extract HTML/Markdown from `.docx`
- `openpyxl.md` — `.xlsx` spreadsheets
