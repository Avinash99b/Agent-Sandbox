# Pillow — `PIL.Image`

Raster image opening, drawing, resizing and format conversion (the maintained fork of PIL).

| | |
|---|---|
| **Version** | 13.0.0 |
| **Import** | `from PIL import Image` |
| **Needs** | — (self-contained; DejaVu TTFs ship with the OS for real fonts) |
| **Best for** | open/save images, thumbnails, drawing text, format and colour tweaks |

## Quick start

```python
from PIL import Image, ImageDraw
im = Image.new("RGB", (100, 50), "white")
ImageDraw.Draw(im).text((5, 5), "Hi")
im.save("c.png")
print(Image.open("c.png").size, Image.open("c.png").mode)  # (100, 50) RGB
```

Output: `(100, 50) RGB`. `Image.open` is lazy — it reads the header only; call
`im.load()` (or do real work) to decode the pixels.

## Common tasks

- **Draw text with a real font** — the default font is tiny; use DejaVu TTF:

```python
from PIL import Image, ImageDraw, ImageFont
font = ImageFont.truetype(
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)
im = Image.new("RGB", (200, 40), "white")
ImageDraw.Draw(im).text((2, 2), "Hello", font=font, fill="black")
im.save("label.png")
```

- **Downscale cheaply** — `thumbnail` resizes *in place* and returns `None`:

```python
im = Image.open("big.jpg")
im.thumbnail((200, 200))       # keeps aspect ratio, in place
```

- **Skip JPEG detail on load (memory saver)** — `draft` lets the codec decode at
  a reduced scale while reading:

```python
im = Image.open("big.jpg")     # 4000x3000
im.draft("RGB", (1000, 750))   # size becomes (1000, 750)
```

- **Resize with an explicit filter** — `im.resize((w, h), Image.Resampling.LANCZOS)`.
- **Convert colour mode** — `im.convert("L")` (grayscale), `im.convert("RGB")`,
  `im.convert("RGBA")`.
- **Save in another format** — pick by extension or pass `format=`:

```python
im.save("c.jpg", quality=90)   # JPEG (lossy)
im.save("c.png")               # PNG (lossless)
im.save("c.webp")              # WebP
im.save("c.bmp"); im.convert("P").save("c.gif")
```

- **Fix camera EXIF orientation** — rotate pixels to upright:

```python
from PIL import Image, ImageOps
im = ImageOps.exif_transpose(Image.open("photo.jpg"))
```

- **Composite / paste** — `Image.alpha_composite(a, b)` for RGBA overlays;
  `base.paste(patch, (x, y))` for a plain copy.
- **Read one pixel** — `im.getpixel((x, y))`; rotate with `im.rotate(90)`.

## Edge cases in this sandbox

- **Address-space ceiling is the real limit.** The job runner sets
  `RLIMIT_AS ≈ 388 MB`. A decoded RGB image costs `width × height × 3` bytes:
  a 9000×9000 image needs ≈ 243 MB just for pixels, so `Image.open(...).load()`
  raises `MemoryError` once anything else (e.g. `import numpy`) is resident.
  Verified: with numpy imported, decoding a 9000×9000 RGB JPEG → `MemoryError`.
- **Process one image at a time.** Do not keep several decoded images alive;
  `del im` after saving, and open → resize/save → close in a loop rather than
  building a list of full images.
- **Decompression-bomb guard.** `Image.MAX_IMAGE_PIXELS` is `89478485`
  (~89 MP). Opening an image above it raises
  `Image.DecompressionBombWarning` (a warning) up to 2× the limit, and
  `Image.DecompressionBombError` beyond that — verified by lowering the limit:

```python
import warnings
from PIL import Image
Image.MAX_IMAGE_PIXELS = 8_000_000     # < file's 12 MP, but < 2x -> warning
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter("always")
    Image.open("big.jpg").size
    print([x.category.__name__ for x in w])   # ['DecompressionBombWarning', ...]
```

  A read can also just `MemoryError` before the bomb guard fires.
- **Fonts available:** `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`,
  `DejaVuSerif.ttf`, `DejaVuSansMono.ttf` (+ bold/oblique variants). Pass the
  path to `ImageFont.truetype`; `ImageFont.load_default()` renders tiny text.
- **Write outputs under the workspace**, not `/tmp` (64 MB tmpfs); scratch
  intermediates belong in `$TMPDIR` and should be cleaned up.

## Pitfalls

- `thumbnail()` mutates the image and returns `None` — don't assign its result.
  Use `resize()` when you need the return value.
- `Image.open` does not decode until you use the image; a corrupt file may only
  fail at `im.load()`. Call `.load()` early inside a `try/except`.
- `convert("P")`/GIF is palette-limited (256 colours) — save photos as JPEG/WebP.
- `draft()` only helps for JPEG (and some other codecs); it is a no-op elsewhere.
- No HEIC/AVIF decoding by default — convert those with an external tool first.

## See also

- `../media/imageio.md` — unified `imageio.v3.imread/imwrite` (more formats, video).
- `../pdf/img2pdf.md` — lossless image → PDF.
- `../pdf/pdf2image.md`, `../pdf/pypdfium2.md` — PDF page → Pillow image.
- `../data/numpy.md` — `np.asarray(im)` for pixel math (watch the memory copy).
