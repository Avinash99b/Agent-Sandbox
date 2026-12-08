# PyMuPDF — `import pymupdf`

Fastest, richest PDF toolkit in the box (bundled MuPDF 1.28): text, layout,
images, links, drawings, rendering and creation.

| | |
|---|---|
| **Version** | 2.2 (MuPDF 1.28) |
| **Import** | `import pymupdf` — primary form; `import fitz` is the legacy alias and still works (with a `FutureWarning`) |
| **Needs** | — (bundles MuPDF) |
| **Best for** | fast text + word/dict geometry, rasterising, links, editing |

## Quick start
```python
import pymupdf
d = pymupdf.open(); pg = d.new_page(); pg.insert_text((72, 72), "Hello")
d.save("c.pdf")
print(repr(d[0].get_text().strip()))     # 'Hello'
print(d[0].get_pixmap(dpi=72).width)     # 595
```
→ `'Hello'` and `595`

## Common tasks
- **Rasterise to PNG** — `pg.get_pixmap(dpi=72).save("out.png")`
- **Words with boxes** — `pg.get_text("words")[0]` → `(x0, y0, x1, y1, "Hello", …)`
- **Layout dict** — `pg.get_text("dict")["blocks"]`
- **Search** — `pg.search_for("World")` → list of `Rect`
- **Links** — `[(l.get("kind"), l.get("uri")) for l in pg.get_links()]`
- **Drawings / vector** — `len(pg.get_drawings())`
- **New page of a size** — `d.new_page(width=200, height=200)`;
  page box `pg.rect` → `Rect(0.0, 0.0, 200.0, 200.0)`
- **HTML box** —
  `rc = pg.insert_htmlbox(pymupdf.Rect(50, 50, 250, 150), "<b>Bold</b> text")`
  returns the unused-space rectangle
- **List images** — `pg.get_images()` (list of `(xref, …)` tuples)

## Edge cases in this sandbox
- Rendering is the memory risk. Verified: a 2000×2000 pt page at `dpi=300`
  (8334×8334 RGB ≈ 208 MB) succeeds at ~284 MB peak RSS, but `dpi=400` fails
  with `pymupdf.mupdf.FzErrorSystem: malloc (370429632 bytes) failed`.
  Keep `dpi` modest and render a few pages at a time under the 388 MB `RLIMIT_AS`.
- No numpy import → no OpenBLAS / thread pinning required.
- **0.2 vCPU**: rendering is CPU-bound and slow; prefer `get_text()` over
  rendering when you only need text.
- Outputs go under the workspace (`HOME=/workspace`); `/tmp` is a 64 MB tmpfs.

## Pitfalls
- Prefer `import pymupdf` as the primary form. `import fitz` is only a **legacy
  alias**: it still works, but it is a separate shim module
  (`fitz is pymupdf` is `False`) and prints this to stderr in 2.2:
  ```
  .../fitz/__init__.py:17: FutureWarning: The `fitz` API is deprecated and will be removed in future. Use `import pymupdf` instead.
  ```
- `insert_text` uses a top-left origin with y increasing downward (opposite of
  reportlab); coordinates are in points (72/inch).
- `get_pixmap()` returns a raster in memory — save/free it; don't accumulate a
  list of full-page pixmaps.

## See also
- `pdfplumber.md` — table extraction when structure matters.
- `pypdf.md` — pure-Python merge/split/encrypt.
- `pikepdf.md` — structural repair/optimise with qpdf.
- `pdfminer.md` — per-character coordinates.
