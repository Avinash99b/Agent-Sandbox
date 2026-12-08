# opencv (cv2) — `import cv2`

Headless OpenCV 5: classic computer-vision I/O and operations over numpy arrays.

| | |
|---|---|
| **Version** | 5.1.0 (`opencv-python-headless` 5.1.0.95) |
| **Import** | `import cv2` |
| **Needs** | numpy + `OPENBLAS_NUM_THREADS=1`; ffmpeg backend (bundled) for video |
| **Best for** | image read/write, colour conversion, resize/filter, video frames |

## Quick start

```python
import cv2, numpy as np
cv2.setNumThreads(1)                    # IMPORTANT: pin OpenCV's own threads
im = np.zeros((20, 20, 3), np.uint8)
print(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).shape)   # (20, 20)
```

Output: `(20, 20)`. Images are ordinary `numpy.ndarray` objects — shape
`(height, width, channels)`, dtype `uint8`.

## Common tasks

- **Read / write an image** — `imread` returns `None` (not an exception) for a
  bad or unreadable path:

```python
im = cv2.imread("in.png")          # BGR, or None
if im is None:
    raise SystemExit("could not read in.png")
cv2.imwrite("out.png", im)         # PNG; .jpg uses default quality
```

- **BGR ↔ RGB** — OpenCV loads channels blue-green-red; PIL/matplotlib use RGB:

```python
rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)   # or a view: im[..., ::-1]
bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
```

- **numpy interop** — slices are views; OpenCV usually wants contiguous data:

```python
print(im[..., ::-1].flags["C_CONTIGUOUS"])                  # False (a view)
ok = np.ascontiguousarray(im[..., ::-1])                    # safe copy
```

- **Resize** — `cv2.resize(im, (w, h), interpolation=cv2.INTER_AREA)` (area is
  good for shrinking; `INTER_LINEAR`/`INTER_CUBIC` for enlarging).
- **Grayscale & blur** — `cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)`,
  `cv2.GaussianBlur(im, (3, 3), 0)`.
- **Draw shapes / text** — all draw in place and return the array:

```python
cv2.rectangle(im, (5, 5), (30, 30), (0, 255, 0), 2)        # BGR colour
cv2.circle(im, (20, 20), 5, (255, 0, 0), -1)
cv2.putText(im, "hi", (2, 38), cv2.FONT_HERSHEY_SIMPLEX,
            0.4, (255, 255, 255), 1)
```

- **Threshold & contours** —

```python
ret, th = cv2.threshold(gray, 10, 255, cv2.THRESH_BINARY)
cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
```

- **Video (ffmpeg backend)** — pick a fourcc and size matching the frames:

```python
w = cv2.VideoWriter("v.mp4", cv2.VideoWriter_fourcc(*"mp4v"), 5, (32, 32))
for _ in range(5):
    w.write(np.zeros((32, 32, 3), np.uint8))
w.release()
cap = cv2.VideoCapture("v.mp4")
ok, frame = cap.read()             # ok is False when the stream ends
cap.release()
```

## Edge cases in this sandbox

- **No GUI.** This is the headless build: there is no `imshow`/`namedWindow`
  window. `cv2.imshow` exists as an attribute but raises
  `error: (-2:Unspecified error) The function is not implemented. Rebuild the
  library with Windows, GTK+ 2.x or Cocoa support`. Persist frames with
  `imwrite` instead of displaying them.
- **Threads must be pinned twice.** Set the OpenBLAS env *before Python starts*
  (numpy aborts otherwise), **and** call `cv2.setNumThreads(1)` after import:

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
```

  Then in code: `import cv2; cv2.setNumThreads(1)`. Without the env fix,
  `import cv2` (which imports numpy) can abort with
  `OpenBLAS error: Memory allocation still failed` / `pthread_create failed`.
- **Address-space ceiling (`RLIMIT_AS ≈ 388 MB`).** Every image is a numpy
  buffer of `height × width × channels` bytes; a 9000×9000 RGB frame is ~243 MB
  before any copy. Convert one image at a time, `del` buffers you are done with,
  and stream video frame-by-frame rather than accumulating a list.
- **Video needs ffmpeg.** Decode/encode is done by OpenCV's ffmpeg backend
  (bundled in this headless wheel — confirm with `cv2.getBuildInformation()`).
  ffmpeg spawns OS threads, so keep `cv2.setNumThreads(1)` and, if a write
  fails, retry the shell with `ulimit -s 2048`.
- **Write deliverables under the workspace**, not `/tmp` (64 MB tmpfs).

## Pitfalls

- `imread` silently returns `None` for a missing/corrupt file; always check it
  before using the array (a bare `None` then breaks `cvtColor` etc.).
- Colour assumes BGR on read/`imwrite`; mixing with PIL/matplotlib without
  `cvtColor` swaps red and blue.
- `findContours` in OpenCV 5 returns a 2-tuple `(contours, hierarchy)` (the old
  3-value form with the source image was removed).
- Non-contiguous slices (e.g. `im[..., ::-1]`) can fail in C++ calls — wrap with
  `np.ascontiguousarray`.
- `cv2.VideoWriter` with a wrong frame size writes nothing; verify the output
  file is non-empty.

## See also

- `Pillow.md` — higher-level image I/O, drawing and font text.
- `../media/imageio.md` — `imageio.v3` read/write and video convenience wrappers.
- `../data/numpy.md` — the array model behind every `cv2` image.
- `../media/imageio-ffmpeg.md`, `../media/ffmpeg-python.md` — external ffmpeg use.
