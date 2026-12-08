# fpdf2 — `from fpdf import FPDF`

Small, text-first PDF writer. Core fonts (helvetica/times/courier) work with no
font files, so it is handy for quick reports, wrapped text, and simple tables.

| | |
|---|---|
| **Version** | 2.9.0 |
| **Import** | `from fpdf import FPDF` |
| **Needs** | — |
| **Best for** | simple multi-page text PDFs, cells, easy tables |

## Quick start
```python
from fpdf import FPDF
p = FPDF(); p.add_page(); p.set_font("helvetica", size=14)
p.cell(40, 10, "Hi"); p.output("c_f.pdf")
```
→ one page reading back text `'Hi'` (via `pypdf`).

## Common tasks
- **Wrapping text** — `p.multi_cell(0, 8, "long text …")` (width `0` = full width)
- **Tables (fpdf2 ≥ 2.7)** —
  ```python
  p = FPDF(); p.add_page(); p.set_font("helvetica", size=12)
  with p.table() as t:
      t.row(["Name", "Age"]); t.row(["A", "1"])
  p.output("tbl.pdf")
  ```
- **Page setup** — `FPDF(orientation="L", unit="mm", format="A4")`
- **Images** — `p.image("g.png", w=20)` (also accepts `x=` / `y=` / `h=`)
- **Unicode** — embed a TTF:
  ```python
  p.add_font("dejavu", "", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
  p.set_font("dejavu", size=14); p.cell(40, 10, "café ☕")
  ```
- **Bytes instead of a file** — `data = p.output()` → a `bytearray`;
  `bytes(data)[:4] == b"%PDF"`
- **Auto page break** — `p.set_auto_page_break(auto=True, margin=15)`
- **Version** — `fpdf.__version__` → `'2.9.0'`

## Edge cases in this sandbox
- Lightweight and dependency-free; it does **not** import numpy, so the
  OpenBLAS/thread-pinning fix is not needed. Text documents stay small in RAM;
  large embedded images are the only real memory risk.
- Page units default to **millimetres** (unlike reportlab's points); `cell` /
  `multi_cell` take `(width, height)` in the current unit.
- Core fonts (`helvetica`, `times`, `courier`, with `B`/`I` styles) need no files
  but are Latin-only — register a TTF (above) for `café`/emoji/CJK.
- Write output under the workspace (`HOME=/workspace`), not `/tmp` (64 MB tmpfs).

## Pitfalls
- `output()` with **no argument** returns the PDF bytes; pass a filename to write to
  disk (`p.output("c.pdf")`). Both work in 2.9.
- `cell()` does not wrap; use `multi_cell()` (or the `table()` API) for long strings.
- HTML/story helpers exist, but for complex layout `reportlab` Platypus is more
  capable.

## See also
- `reportlab.md` — heavier layout engine (Platypus tables, flowables).
- `pypdf.md` — post-process the produced PDF.
- `../images/Pillow.md` — create images to embed.
