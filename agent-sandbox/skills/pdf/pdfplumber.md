# pdfplumber — `import pdfplumber`

Table- and word-oriented PDF text extraction built on pdfminer.six, with visual
debugging via `to_image()`.

| | |
|---|---|
| **Version** | 0.11.11 |
| **Import** | `import pdfplumber` |
| **Needs** | pdfminer.six (dependency); `to_image()` uses pypdfium2 + Pillow |
| **Best for** | extracting tables and words from text-based PDFs |

## Quick start
```python
import pdfplumber
with pdfplumber.open("c.pdf") as pdf:
    print(pdf.pages[0].extract_text().strip())   # Hello
    print(pdf.pages[0].extract_tables())         # []
```
→ `Hello` and `[]`

## Common tasks
- **Extract tables** — `page.extract_tables()` → list of tables, each a list of
  rows of cell strings. A small bordered grid gives
  `[[['name', 'qty'], ['apple', '3']]]`
- **Words with positions** — `page.extract_words()` → dicts with `text`, `x0`,
  `top`, `x1`, `bottom`
- **Page size** — `page.width`, `page.height` (points)
- **Crop a region** — `page.crop((40, 40, 260, 130)).extract_text()`
- **Preserve layout** — `page.extract_text(layout=True)` keeps spacing/columns
- **First table only** — `page.extract_table()` → `[['name', 'qty'], ['apple', '3']]`
- **Document metadata** — `pdf.metadata` (a dict; `{}` when the PDF has none)
- **Raw primitives** — `len(page.lines)`, `len(page.chars)`, `page.rects`
- **Render for debugging** — `page.to_image(resolution=72).save("pl.png")`
- **Iterate pages** — `for page in pdf.pages: ...`

## Edge cases in this sandbox
- Strictly text-based: a scanned PDF returns `''` and `[]`. OCR first
  (e.g. ocrmypdf + tesseract) if the source is an image.
- It wraps pdfminer.six, so it is **slower than PyMuPDF**; on large files prefer
  PyMuPDF for raw text and use pdfplumber only where tables matter.
- `RLIMIT_AS` ≈ **388 MB** / **0.2 vCPU**: `to_image()` renders via pypdfium2 and
  can be memory/CPU heavy — keep `resolution` at 72–150 and process pages lazily.
- No numpy import → OpenBLAS / thread-stack gotchas do not apply.
- `HOME=/workspace`; `/tmp` is a 64 MB tmpfs, so write output PNGs/files under
  the workspace.

## Pitfalls
- Always use `with pdfplumber.open(...)` (or `.close()`) — the parser holds an
  open file handle and open files are capped at 1024.
- `extract_tables()` depends on ruling lines/whitespace; borderless or merged
  cells often come back merged or split — tune `table_settings`.
- Table extraction can be slow on wide pages; crop to the table area first.
- `to_image()` needs Pillow + pypdfium2 (both installed); it is only for visual
  inspection, not part of the text/table extraction path.

## See also
- `pdfminer.md` — the lower-level engine, for coordinates.
- `pymupdf.md` — much faster text and rendering.
- `pypdf.md` — merge/split/encrypt.
- `pikepdf.md` — structural repair/optimise.
