# ocrmypdf — `import ocrmypdf`

Adds a searchable text layer to scanned/image-only PDFs using **tesseract**, with
qpdf/ghostscript behind the scenes. Keeps the original page images and can emit
PDF/A.

| | |
|---|---|
| **Version** | 17.15.1 |
| **Import** | `import ocrmypdf` |
| **Needs** | tesseract 5.5.0 (`eng`+`osd`), ghostscript 10.05, qpdf 12.2 — all installed |
| **Best for** | OCR a scanned PDF in place; keep the page images |

## Quick start
```python
import ocrmypdf
ocrmypdf.ocr("imageonly.pdf", "out.pdf", language="eng", progress_bar=False, jobs=1)
```
→ `out.pdf` has the same pages plus a text layer; `pypdf` reads back
`'Invoice 12345'`.

## Common tasks
- **Sidecar plain text** —
  `ocrmypdf.ocr("in.pdf", "out.pdf", sidecar="out.txt", language="eng", progress_bar=False, jobs=1)`
- **Skip pages that already have text** — add `skip_text=True` (leaves them as-is)
- **Re-OCR an already-text PDF** — `redo_ocr=True`
- **Replace an existing text layer** — `force_ocr=True` (see the memory note)
- **Rotate pages by detected text** — `rotate_pages=True`
- **Deskew scans** — `deskew=True`
- **Output form** — `output_type="pdf"` (plain PDF) or `output_type="pdfa"` (PDF/A)
- **Disable re-compression** — `optimize=0` (values `0`–`3`)
- **All jobs serial** — always pass `jobs=1` in this box

## Edge cases in this sandbox
- **Refuses PDFs that already contain text.** The default run raises
  `ocrmypdf.PriorOcrFoundError: page 1 already has text! - aborting (use --force-ocr …)`.
  Add `skip_text=True`, `redo_ocr=True`, or `force_ocr=True`.
- **`force_ocr` is memory-hungry.** Verified: on a native-text 300 dpi A4 page it
  died with `MemoryError: std::bad_alloc` at the 388 MB `RLIMIT_AS`; a multi-page
  300 dpi job segfaulted outright (exit 139). Use `jobs=1`, process **a few pages at
  a time**, and keep page resolution modest.
- **Only `eng` (+`osd`) traineddata is installed** — `tesseract --list-langs` prints
  `eng` and `osd`. A missing language raises `MissingDependencyError: OCR engine does
  not have language data …`; no model download is configured here.
- **Always `jobs=1`.** The default spawns one worker per host core, but the cgroup
  gives only 0.2 vCPU and 512 MB RAM — parallel OCR jobs exceed the cap.
- Runs tesseract/gs/qpdf as **subprocesses** and uses temporary files. `/tmp` is a
  64 MB tmpfs; if large jobs fail on temp space, point `TMPDIR` at the workspace.
- Output must be written under the workspace (`HOME=/workspace`), not `/tmp`.

## Pitfalls
- `ocrmypdf.ocr()` returns an exit-code `int` (`0` on success), **not** the PDF —
  inspect the output file, not the return value.
- OCR quality depends on the raster: ~300 dpi is the sweet spot, but that is exactly
  where memory bites in this box — downscale or split when needed.
- `--clean` / `--clean-final` need **unpaper**, which is **not installed**;
  `deskew=True` and `rotate_pages=True` do work without it.

## See also
- `pdf2image.md` / `pypdfium2.md` — rasterise pages before OCR.
- `img2pdf.md` — package scanned images into the input PDF.
- `pypdf.md` / `pikepdf.md` — inspect/split/optimise the OCR'd result.
- `pymupdf.md` — verify the added text layer.
