# pdf2image — `from pdf2image import convert_from_path`

Rasterise PDF pages to Pillow images by shelling out to **poppler**
(`pdftoppm` / `pdftocairo`). The lightweight PDF → image path.

| | |
|---|---|
| **Version** | 1.17.1 |
| **Import** | `from pdf2image import convert_from_path` |
| **Needs** | poppler (`pdftoppm`, `pdftocairo`, `pdfinfo`) — installed |
| **Best for** | turning PDF pages into Pillow / numpy rasters |

## Quick start
```python
from pdf2image import convert_from_path
imgs = convert_from_path("c.pdf", dpi=72)
print(len(imgs), imgs[0].size)     # 1 (595, 842)
```
→ `1 (595, 842)`

## Common tasks
- **Batch a page range** — `convert_from_path("c.pdf", dpi=100, first_page=2, last_page=3)`
- **From bytes** — `convert_from_bytes(open("c.pdf","rb").read(), dpi=72)`
- **Write PNGs to disk** — `convert_from_path("c.pdf", dpi=72, fmt="png", output_folder=".")`
  (each image's `.format` is `"PNG"`; a folder you pass yourself is kept)
- **Grayscale** — `convert_from_path("c.pdf", dpi=72, grayscale=True)[0].mode` → `"L"`
- **Faster C++ backend** — `convert_from_path("c.pdf", dpi=72, use_pdftocairo=True)`
- **Force one worker** — `convert_from_path("c.pdf", dpi=72, thread_count=1)`
- **Page info without rendering** — `pdfinfo_from_path("c.pdf")` →
  `{'Pages': 2, 'Page size': '595 x 842 pts (A4)', ...}`
- **Save / hand to numpy** —
  ```python
  img = convert_from_path("c.pdf", dpi=72)[0]
  img.save("page1.png")
  import numpy as np
  arr = np.asarray(img)              # (H, W, 3) uint8
  ```

## Edge cases in this sandbox
- `dpi` scales **pixels**, and memory grows with the square: a 300 dpi A4 RGB page
  is 2480×3508×3 ≈ 26 MB in RAM, and the default backend holds every requested
  page at once. Under the 388 MB `RLIMIT_AS` cap: **keep `dpi` modest (72–150)**
  and render a few pages at a time with `first_page` / `last_page`.
- Default `dpi=200`, default `thread_count=1`. On the 0.2 vCPU cgroup more threads
  usually just add poppler processes — leave it at 1.
- **No `__version__` attribute.** Use `importlib.metadata.version("pdf2image")` →
  `'1.17.1'`.
- If poppler is missing you get `PDFInfoNotInstalledError`; a bad path raises
  `PDFPageCountError` (both from `pdf2image.exceptions`).
- `np.asarray` is the only numpy-touching step; if you import numpy at all, apply
  the `OPENBLAS_NUM_THREADS=1` fix first (see the box notes).
- Write outputs under the workspace (`HOME=/workspace`), not `/tmp`.

## Pitfalls
- `size=(w, h)` overrides `dpi`: the page is scaled to exactly that pixel size
  (verified `size=(200, 400)` → `(200, 400)`).
- `convert_from_*` returns **Pillow Images** held in memory, not files — save them
  explicitly (`.save(...)` / `.load()`).
- Rendering is CPU-bound; prefer `pymupdf` / `pypdfium2` when you also need text.

## See also
- `pypdfium2.md` — self-contained fast rasteriser (no poppler needed).
- `pymupdf.md` — render *and* extract text/vectors in one library.
- `../images/Pillow.md` — post-process the returned images.
- `img2pdf.md` — the inverse direction (images → PDF).
