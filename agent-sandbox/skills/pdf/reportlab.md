# reportlab — `from reportlab.pdfgen import canvas`

Powerful, pure-Python PDF **generator**: low-level canvas drawing plus the
Platypus layout engine. Ships the 14 standard fonts, so no font files are needed.

| | |
|---|---|
| **Version** | 5.1.3 |
| **Import** | `from reportlab.pdfgen import canvas` (and `reportlab.platypus`) |
| **Needs** | — |
| **Best for** | programmatic layout, tables, invoices, headers/footers |

## Quick start
```python
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
c = canvas.Canvas("c.pdf", pagesize=A4); c.drawString(72, 720, "Hi")
c.showPage(); c.save()
```
→ one A4 page; `pypdf` reads the text back as `'Hi'`.

## Common tasks
- **Platypus (flowing text)** —
  ```python
  from reportlab.platypus import SimpleDocTemplate, Paragraph
  from reportlab.lib.styles import getSampleStyleSheet
  styles = getSampleStyleSheet()
  SimpleDocTemplate("x.pdf").build([Paragraph("Hi", styles["Normal"])])
  ```
- **Table with grid** —
  ```python
  from reportlab.platypus import Table, TableStyle
  from reportlab.lib import colors
  t = Table([["A", "B"], [1, 2]])
  t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                         ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
  ```
- **Inline markup** — `Paragraph("Hello <b>world</b>", styles["Normal"])` → bold run
- **Page break** — `from reportlab.platypus import PageBreak`; put `PageBreak()` in
  the story (a 2-item story builds 2 pages)
- **Images** — `c.drawImage("logo.png", 72, 600, width=64, height=64)`
- **Standard fonts** — `c.setFont("Helvetica-Bold", 18)`, `"Times-Roman"`,
  `"Courier"`, … (no files needed)
- **Unicode text** — register a TTF first:
  ```python
  from reportlab.pdfbase import pdfmetrics
  from reportlab.pdfbase.ttfonts import TTFont
  pdfmetrics.registerFont(TTFont("DejaVu", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
  c.setFont("DejaVu", 14); c.drawString(72, 720, "café ☕")
  ```
- **Centre text / metadata** — `c.drawCentredString(306, 560, "centered")`,
  `c.setTitle("Report")`

## Edge cases in this sandbox
- Pure Python, no external binaries; typical documents stay well under the 388 MB
  `RLIMIT_AS`. Build long reports as a Platypus story so it paginates, rather than
  one giant canvas pass.
- Coordinates are PDF-native: origin **bottom-left**, y increases **upward**, units
  are points (72/inch) — the opposite of `pymupdf.insert_text`.
- reportlab does not import numpy, so the OpenBLAS/thread-pinning fix is **not**
  required here.
- The built-in standard fonts cover Latin text only; for `café`/emoji/CJK register a
  DejaVu TTF (above).
- Write output under the workspace (`HOME=/workspace`), not `/tmp`.

## Pitfalls
- `canvas` is imperative: call `showPage()` per page and `save()` last, or the file
  is invalid.
- Inline `<b>`/`<i>` markup works inside `Paragraph`/Platypus, **not** in
  `canvas.drawString`.
- `drawImage` without `width`/`height` can place the image at natural size and
  overflow the page — pass explicit sizes.

## See also
- `fpdf2.md` — lighter text-first PDF writer with core fonts.
- `pypdf.md` / `pikepdf.md` — merge, encrypt, optimise the result.
- `../images/Pillow.md` — generate images to embed.
