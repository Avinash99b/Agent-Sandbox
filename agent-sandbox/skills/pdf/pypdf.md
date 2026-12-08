# pypdf — `import pypdf`

Pure-Python PDF library for reading, splitting, merging, rotating and
encrypting PDFs — no external binary required.

| | |
|---|---|
| **Version** | 7.3.0 |
| **Import** | `import pypdf` |
| **Needs** | — (pure Python) |
| **Best for** | merge/split/rotate/encrypt and light text extraction |

## Quick start
```python
import pypdf
w = pypdf.PdfWriter(); w.add_blank_page(width=200, height=200); w.write("c.pdf")
print(len(pypdf.PdfReader("c.pdf").pages))   # 1
```
→ `1`

## Common tasks
- **Merge PDFs** — append each source reader to a writer:
```python
w = pypdf.PdfWriter()
for f in ["a.pdf", "b.pdf"]:
    w.append(pypdf.PdfReader(f))
w.write("merged.pdf")
```
- **Copy one page** — `w = pypdf.PdfWriter(); w.add_page(pypdf.PdfReader("src.pdf").pages[0]); w.write("one.pdf")`
- **Extract text** — `pypdf.PdfReader("c.pdf").pages[0].extract_text().strip()` → `'Hello'`
- **Rotate a page** — `pg = reader.pages[0]; pg.rotate(90)`; then
  `pypdf.PdfReader("rot.pdf").pages[0].rotation` → `90`
- **Encrypt / decrypt** — `w.encrypt("pw")`; then
  `r = pypdf.PdfReader("enc.pdf"); r.is_encrypted  # True; r.decrypt("pw")`
- **Metadata** — write `w.add_metadata({"/Title": "My Title"})`; read
  `pypdf.PdfReader("meta.pdf").metadata.title` → `'My Title'`

## Edge cases in this sandbox
- `RLIMIT_AS` ≈ **388 MB**, cgroup **512 MB / 0.2 vCPU**. pypdf is pure Python and
  *slow* — a large/scanned PDF can hit the default 900 s `RLIMIT_CPU` before it
  finishes. Process page ranges, not whole books.
- pypdf does **not** import numpy, so the OpenBLAS / thread-stack gotchas do not
  apply (verified: all five pdf libs import with no thread-pinning env vars).
- `HOME=/workspace`, and `/tmp` is a **64 MB tmpfs**; write output PDFs under the
  workspace (use `.tmp` for scratch), never rely on `/tmp` for big files.
- Never hardcode `/workspace` inside a script — use the cwd or `$AGENT_WORKSPACE`.

## Pitfalls
- A `PdfWriter` keeps every page in RAM until `write()`; a 1000-page merge can
  exhaust the AS limit — merge in batches.
- Reading text from an encrypted file fails until `reader.decrypt(pw)` succeeds.
- `extract_text()` is best-effort; spacing/columns may be wrong — use pdfplumber
  or PyMuPDF when layout matters.
- No OCR: scanned image PDFs yield empty text.

## See also
- `pikepdf.md` — repair/optimise/linearise via the qpdf engine.
- `pymupdf.md` — faster text, rasterisation, links/drawings.
- `pdfplumber.md` — table extraction.
- `pdfminer.md` — low-level layout coordinates.
