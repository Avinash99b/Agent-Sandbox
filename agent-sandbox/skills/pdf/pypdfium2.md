# pypdfium2 — `import pypdfium2 as pdfium`

Self-contained, fast C++ PDF renderer and text helper built on Google's PDFium.
No external binaries — a good default rasteriser when you don't want poppler.

| | |
|---|---|
| **Version** | 5.15.2 |
| **Import** | `import pypdfium2 as pdfium` |
| **Needs** | — (bundles PDFium) |
| **Best for** | fast page → Pillow/numpy raster, basic text extraction |

## Quick start
```python
import pypdfium2 as pdfium
doc = pdfium.PdfDocument("c.pdf")
img = doc[0].render(scale=1).to_pil()
print(img.size)                     # (595, 842)
```
→ `(595, 842)` (scale 1 = 72 dpi on an A4 page)

## Common tasks
- **Higher resolution** — `doc[0].render(scale=2).to_pil().size` → `(1190, 1684)`
- **numpy / OpenCV** — `doc[0].render(scale=1).to_numpy()` → `(842, 595, 3)`
  (H, W, channels — note the H/W order)
- **Page count** — `len(doc)`
- **Text layer** —
  ```python
  textpage = doc[0].get_textpage()
  print(textpage.get_text_range().strip())   # 'Hello'
  ```
- **Save a raster** — `doc[0].render(scale=2).to_pil().save("page1.png")`
- **Context manager / explicit close** —
  ```python
  with pdfium.PdfDocument("c.pdf") as doc:
      print(len(doc), doc[0].render(scale=1).to_pil().size)
  ```
- **Version** — `importlib.metadata.version("pypdfium2")` → `'5.15.2'`

## Edge cases in this sandbox
- **No `V_PYPDFIUM2` attribute in 5.15.2** — accessing it raises `AttributeError`
  (`V_LIBPDFIUM` is absent too). Read the version from
  `importlib.metadata.version("pypdfium2")` instead.
- Memory grows with `scale²`. `scale=2` on A4 is ~6 MB RGB; `scale=4` (≈288 dpi,
  2380×3368) is ~24 MB per page. Render and save one page at a time instead of
  keeping a list of full-size bitmaps under the 388 MB `RLIMIT_AS`.
- `.to_numpy()` imports numpy → set `OPENBLAS_NUM_THREADS=1` (and friends) before
  importing, or numpy can abort (see the box notes).
- Pure C++ and fast even on the 0.2 vCPU cgroup; no poppler/ghostscript required.
- Write output under the workspace (`HOME=/workspace`), not `/tmp`.

## Pitfalls
- `scale` is a **linear multiplier, not a dpi**: effective dpi = `72 * scale`
  (so `scale=2` is 144 dpi). Full `img.size` is in pixels.
- Bitmaps are independent of `doc`; extract/save what you need before closing the
  document.
- Text extraction is basic — for tables or per-word coordinates use
  `pdfplumber` / `pymupdf`.

## See also
- `pdf2image.md` — poppler-backed alternative.
- `pymupdf.md` — richest text/vector/editing toolkit.
- `../images/Pillow.md` — manipulate the returned images.
- `ocrmypdf.md` — OCR a PDF that pypdfium2 can only rasterise.
