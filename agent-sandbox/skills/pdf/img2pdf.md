# img2pdf — `import img2pdf`

Losslessly embed JPEG/PNG/… images into a PDF — JPEGs are copied in, not
re-encoded. The right tool for turning scans/screenshots into a PDF with no
quality loss.

| | |
|---|---|
| **Version** | 0.6.3 |
| **Import** | `import img2pdf` |
| **Needs** | — (Pillow only on some PNG/transparency paths) |
| **Best for** | image → PDF, lossless, scriptable, many pages |

## Quick start
```python
import img2pdf
data = img2pdf.convert("img.png")          # returns bytes
with open("out.pdf", "wb") as f:
    f.write(img2pdf.convert(["img.png", "img2.png"]))
```
→ `data` starts with `b'%PDF'`; `out.pdf` has 2 pages.

## Common tasks
- **One image → bytes** — `img2pdf.convert("img.jpg")` → `bytes`
- **Many images → one PDF** — `img2pdf.convert(["a.jpg", "b.png", "c.jpg"])`
- **From open files / bytes** —
  `img2pdf.convert([open("a.jpg", "rb"), open("b.png", "rb")])` or
  `img2pdf.convert(open("a.jpg", "rb").read())`
- **Explicit page size** —
  ```python
  import img2pdf
  lay = img2pdf.get_layout_fun((img2pdf.mm_to_pt(100), img2pdf.mm_to_pt(100)))
  pdf = img2pdf.convert("b.png", layout_fun=lay)
  ```
- **Force a dpi** — `img2pdf.convert("a.jpg", layout_fun=img2pdf.get_fixed_dpi_layout_fun((300, 300)))`
- **Apply EXIF rotation** — `img2pdf.convert("a.jpg", rotation=img2pdf.Rotation.ifvalid)`
- **Point helpers** — `img2pdf.in_to_pt(3)`, `img2pdf.mm_to_pt(100)`
- **Version** — `img2pdf.__version__` → `'0.6.3'`

## Edge cases in this sandbox
- Lossless by design: a JPEG is embedded as-is, so output is small and pixel-identical.
  PNG goes through a lossless (Flate) path; an RGBA PNG triggers a soft-mask
  (`/SMask`) and prints `Image contains an alpha channel. Computing a separate soft
  mask …` — still lossless.
- Each source image is read into memory while being packaged. A batch of
  high-resolution 300 dpi A4 scans can approach the 388 MB `RLIMIT_AS`; convert in
  smaller batches if you hit `MemoryError`.
- No external binaries (no ghostscript/poppler) and it does not import numpy.
- Write the PDF under the workspace (`HOME=/workspace`), not `/tmp` (64 MB tmpfs).

## Pitfalls
- `convert()` returns **bytes** — you must write them yourself (`open(path, "wb")`).
- Bad/unsupported inputs raise `TypeError`; pass real image files (JPEG/PNG/TIFF/…).
- It only packages images. If you need text/layout on top, build the PDF with
  `reportlab` / `fpdf2`, or attach a text layer afterwards with `ocrmypdf`.

## See also
- `pdf2image.md` / `pypdfium2.md` — the reverse: PDF → images.
- `../images/Pillow.md` — crop/scale/convert images first.
- `ocrmypdf.md` — add a searchable text layer to the result.
