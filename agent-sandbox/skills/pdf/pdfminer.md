# pdfminer.six — `from pdfminer.high_level import extract_text`

Low-level pure-Python PDF text/layout extraction with coordinates (the engine
underneath pdfplumber).

| | |
|---|---|
| **Version** | 20260107 |
| **Import** | `import pdfminer` — high-level helpers in `pdfminer.high_level` |
| **Needs** | — (pure Python) |
| **Best for** | per-character/line coordinates and custom layout parsing |

## Quick start
```python
from pdfminer.high_level import extract_text
print(repr(extract_text("c.pdf").strip()))   # 'Hello'
```
→ `'Hello'`

## Common tasks
- **One page only** — `extract_text("src.pdf", page_numbers=[0])` → `'First page text'`
- **Tune line merging** —
  `from pdfminer.layout import LAParams; extract_text("src.pdf", laparams=LAParams(line_margin=0.5))`
- **Layout objects with coordinates** —
```python
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTTextContainer
for i, layout in enumerate(extract_pages("src.pdf")):
    texts = [el.get_text().strip() for el in layout if isinstance(el, LTTextContainer)]
    print(i, tuple(round(v) for v in layout.bbox), texts)
# 0 (0, 0, 300, 200) ['First page text']
```
- **Limit output pages** — `extract_text("ab.pdf", maxpages=1)` → only page 1 (`'A\n\n\x0c'`)
- **Encoding** — `extract_text(path, codec="utf-8")` (the default).
- **Password-protected** — `extract_text("s.pdf", password="pw")`
- **File object / bytes stream** — `extract_text(open("s.pdf", "rb"))` works too.

## Edge cases in this sandbox
- Pure Python and **the slowest** of the pdf text extractors — a big or scanned
  PDF can exceed the default 900 s `RLIMIT_CPU` at **0.2 vCPU**. Prefer PyMuPDF
  for bulk text; use pdfminer when you need exact layout coordinates.
- `RLIMIT_AS` ≈ **388 MB** / **512 MB** cgroup. `extract_pages()` yields the whole
  page layout tree; iterate and discard rather than materialising every page.
- No numpy import → no OpenBLAS / thread-stack pinning needed.
- Inputs may be a `str` path, `pathlib.Path`, or an open binary file object
  (`io.IOBase`).
- `HOME=/workspace`; keep scratch in the workspace `.tmp`; `/tmp` is a 64 MB tmpfs.

## Pitfalls
- `extract_text()` joins pages with the form-feed character `\x0c`; split on it
  if you need page boundaries (`'A\n\n\x0cB\n\n\x0c'` for a two-page file).
- Default `LAParams` can glue/split lines oddly — pass a tuned `LAParams` when
  columns matter.
- Returns `''` for image-only PDFs (no OCR).
- Reading is read-only: this library does not write PDFs — use pypdf/PyMuPDF for
  that.

## See also
- `pdfplumber.md` — friendlier API over this engine, with tables.
- `pymupdf.md` — much faster text extraction and rendering.
- `pypdf.md` — merge/split/encrypt.
- `pikepdf.md` — structural repair/optimise.
