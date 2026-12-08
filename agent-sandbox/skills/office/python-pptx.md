# python-pptx — `from pptx import Presentation`

Create and edit PowerPoint `.pptx` presentations: slides, layouts, text boxes, tables, pictures and speaker notes.

| | |
|---|---|
| **Version** | 1.0.2 |
| **Import** | `from pptx import Presentation` |
| **Needs** | Pillow (bundled dep; needed for images) |
| **Best for** | Building or editing `.pptx` decks programmatically |

## Quick start
```python
from pptx import Presentation
from pptx.util import Inches
p = Presentation()
s = p.slides.add_slide(p.slide_layouts[6])          # 6 = Blank
s.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1)).text_frame.text = "Hi"
p.save("c.pptx")
print(len(Presentation("c.pptx").slides._sldIdLst))   # 1
```
`1`

## Common tasks
- **Layouts** — `p.slide_layouts[0]` Title, `[1]` Title+Content, `[6]` Blank (11 layouts in the default template)
- **Add a slide** — `slide = p.slides.add_slide(layout)`
- **Title placeholder** — `slide.shapes.title.text = "Deck"`
- **Body placeholder** — `slide.placeholders[1].text = "Subtitle"`
- **Text box** — `slide.shapes.add_textbox(left, top, width, height).text_frame.text = "Hello"`
- **Table** — `slide.shapes.add_table(rows, cols, left, top, w, h).table.cell(0, 0).text = "A"`
- **Picture** — `slide.shapes.add_picture("pic.png", Inches(1), Inches(1), width=Inches(1))`
- **Speaker notes** — `slide.notes_slide.notes_text_frame.text = "note"`
- **Units** — `pptx.util.Inches`, `Pt`, `Cm`, `Emu` (slide is 10 × 7.5 in = 9144000 × 6858000 EMU)

```python
from pptx import Presentation
from pptx.util import Inches, Pt

prs = Presentation()                                   # default 10 x 7.5 in deck
slide = prs.slides.add_slide(prs.slide_layouts[1])     # Title and Content
slide.shapes.title.text = "Deck"
slide.placeholders[1].text = "Subtitle"

body = prs.slides.add_slide(prs.slide_layouts[6])      # Blank
box = body.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
box.text_frame.text = "Hello"
body.shapes.add_table(2, 2, Inches(1), Inches(2.5), Inches(5), Inches(1.5)).table.cell(0, 0).text = "A"
slide.notes_slide.notes_text_frame.text = "note"

prs.save("deck.pptx")

out = Presentation("deck.pptx")
print(len(out.slides))                                  # 2
print(out.slides[0].shapes.title.text)                  # Deck
```

## Edge cases in this sandbox
- **No LibreOffice.** There is no renderer/converter, so you cannot turn `.pptx` into PDF or images here. Build PDFs with `reportlab`/`fpdf2`, or rasterise existing PDFs with `pymupdf`.
- **Memory (RLIMIT_AS ≈ 388 MB).** The whole presentation is held in RAM; embedded pictures dominate. Downscale/pre-compress images with Pillow before adding, and keep peak RSS < ~350 MB.
- **HOME=/workspace.** Save with relative paths or under `$AGENT_WORKSPACE`; never hardcode `/workspace`. Publish the finished deck with `present_file`.
- python-pptx opens **existing** `.pptx` files too, so you can read and modify them.

## Pitfalls
- Only OOXML `.pptx` is supported — legacy `.ppt` is not.
- Position/size arguments are EMU; always wrap numbers in `Inches`/`Pt`/`Cm`.
- `prs.slides` is a custom sequence, not a list; `slides._sldIdLst` is an internal detail (prefer `len(prs.slides)`).
- `slide_layouts[6]` (Blank) has **no** placeholders — use `add_textbox`; layouts like `[1]` expose `shapes.title` and `placeholders[1]`.
- Setting `text_frame.text` replaces all runs; for mixed styling use `text_frame.paragraphs[0].add_run()` and set `.font` on each run.
- A picture path must exist at call time; wrong paths raise at `add_picture`, not at save.

## See also
- `python-docx.md` — Word `.docx` sibling
- `odfpy.md` — ODF presentations/spreadsheets/text
- `mammoth.md` — extracting content from Word documents
