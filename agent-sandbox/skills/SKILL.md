# Agent-Sandbox library skills

Reference cards for the Python libraries preinstalled in the **Agent-Sandbox**
shell. Before you script a conversion, read the matching file here — it tells you
the exact call that works, and the traps that bite in this box.

Every file is one library: quick start, common tasks, and the edge cases that are
specific to this sandbox (the memory cap, the thread-stack trap, the paths).

## Map of this directory

| Folder | Libraries | Reach for it when … |
|---|---|---|
| [`pdf/`](pdf) | pypdf, pikepdf, pymupdf, pdfplumber, pdfminer, pdf2image, pypdfium2, reportlab, fpdf2, img2pdf, ocrmypdf | reading, splitting, merging, extracting, rendering, OCR-ing or **creating** PDFs |
| [`office/`](office) | python-docx, mammoth, openpyxl, xlsxwriter, xlrd, python-pptx, odfpy | Word / Excel / PowerPoint / ODF — read, edit, generate |
| [`data/`](data) | numpy, pandas | arrays, tables, CSV/Excel analytics — **read this first, it has the thread-export trap** |
| [`images/`](images) | Pillow, opencv | raster images: load, edit, resize, filter, draw, OCR prep |
| [`media/`](media) | ffmpeg-python, imageio, imageio-ffmpeg, pydub, moviepy | audio & video: transcode, cut, re-encode, extract frames/audio |
| [`text/`](text) | markdown, beautifulsoup4, lxml, PyYAML, tabulate | parsing/generating HTML, XML, YAML, Markdown, tables |
| [`system/`](system) | psutil | process/system introspection (with the cgroup caveat) |

Per-library index:

- **pdf/** — [`pypdf`](pdf/pypdf.md) · [`pikepdf`](pdf/pikepdf.md) ·
  [`pymupdf`](pdf/pymupdf.md) · [`pdfplumber`](pdf/pdfplumber.md) ·
  [`pdfminer`](pdf/pdfminer.md) · [`pdf2image`](pdf/pdf2image.md) ·
  [`pypdfium2`](pdf/pypdfium2.md) · [`reportlab`](pdf/reportlab.md) ·
  [`fpdf2`](pdf/fpdf2.md) · [`img2pdf`](pdf/img2pdf.md) ·
  [`ocrmypdf`](pdf/ocrmypdf.md)
- **office/** — [`python-docx`](office/python-docx.md) ·
  [`mammoth`](office/mammoth.md) · [`openpyxl`](office/openpyxl.md) ·
  [`xlsxwriter`](office/xlsxwriter.md) · [`xlrd`](office/xlrd.md) ·
  [`python-pptx`](office/python-pptx.md) · [`odfpy`](office/odfpy.md)
- **data/** — [`numpy`](data/numpy.md) · [`pandas`](data/pandas.md)
- **images/** — [`Pillow`](images/Pillow.md) · [`opencv`](images/opencv.md)
- **media/** — [`ffmpeg-python`](media/ffmpeg-python.md) ·
  [`imageio`](media/imageio.md) · [`imageio-ffmpeg`](media/imageio-ffmpeg.md) ·
  [`pydub`](media/pydub.md) · [`moviepy`](media/moviepy.md)
- **text/** — [`markdown`](text/markdown.md) ·
  [`beautifulsoup4`](text/beautifulsoup4.md) · [`lxml`](text/lxml.md) ·
  [`PyYAML`](text/PyYAML.md) · [`tabulate`](text/tabulate.md)
- **system/** — [`psutil`](system/psutil.md)

---

## The box (measured, not aspirational)

- Container `agent-sandbox:latest` (python:3.12-slim). Your shell is a `bash -lc`
  job under bubblewrap with a scrubbed environment.
- **CPU:** 0.2 vCPU. `nproc`/`os.cpu_count()` may show the *host's* cores (12) —
  ignore them. Run work **serially**; threads and parallel jobs mostly add overhead.
- **Memory:** 512 MB cgroup, but a hard **RLIMIT_AS ≈ 388 MB per process** bites
  first. Keep peak RSS under **~350 MB**; treat large allocations as failures
  (`MemoryError`).
- **Disk:** `/` is read-only. Only the workspace, `/tmp` (a **64 MB tmpfs**) and
  `/data` are writable — `/data` is the app's, never touch it. Max file size
  **2 GiB**, 1024 open files, CPU time = the job timeout (default **900 s**).
- **Env:** `HOME=$AGENT_WORKSPACE` (the workspace), `PATH=/usr/local/bin:/usr/bin:/bin`,
  `LANG=C.UTF-8`, `TERM=dumb`.
- **Network:** usually on but slow. `pip install --user` works and persists in the
  workspace.

> Start each task with one probe and reuse the answer:
> `nproc; cat /sys/fs/cgroup/memory.max; ulimit -a; df -h "$AGENT_WORKSPACE"; command -v ffmpeg pdftoppm tesseract`

---

## Two traps that break nearly everything

### 1. OpenBLAS aborts unless threads are pinned
Any library that imports numpy (numpy, pandas, opencv, moviepy, ImageIO, fpdf2 …)
**aborts the process** without thread limits:

```
OpenBLAS error: Memory allocation still failed after 10 retries, giving up.
```

Fix — pin **before** Python starts:

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
```

(Setting `os.environ[...]` before `import numpy` also works.) With any one of
these `=1` the import succeeds in ~13–40 MB.

### 2. Lower the thread stack before thread-spawning binaries
`ffmpeg`, `pandoc` and encoders fail under the AS cap:

```
pthread_create() failed: Resource temporarily unavailable      (ffmpeg, rc 245)
pandoc: failed to create OS thread: Cannot allocate memory
```

Fix:

```bash
ulimit -s 2048        # 2 MB per-thread stack (default is 8 MB)
ffmpeg -threads 1 -filter_threads 1 ...
```

---

## Golden command prefix

Put this at the top of any multi-step shell job:

```bash
ulimit -s 2048                                            # for ffmpeg/pandoc
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
       MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1            # for numpy/pandas/cv2
nice -n 10 ...                                            # be polite to the 0.2 vCPU
```

## System tools also available (no Python wrapper needed)

`ffmpeg`/`ffprobe` 7.1.6 · poppler `pdftotext`/`pdftoppm`/`pdfinfo` 25.03 ·
`tesseract` 5.5 (**eng + osd only**) · `qpdf` 12.2 · `pandoc` 3.1 (needs
`ulimit -s 2048`) · ImageMagick `magick`/`convert` 7.1 · `ghostscript` 10.05 ·
`zip`/`7z` · `git` · `curl`. DejaVu fonts at `/usr/share/fonts/truetype/dejavu/`.

## Two end-to-end examples

**Image → OCR'd searchable PDF → present**
```bash
ulimit -s 2048
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
# tesseract handles a single image; ocrmypdf needs a PDF, so wrap it first
python3 - <<'PY'
from PIL import Image
import img2pdf, ocrmypdf
Image.open("scan.png").convert("RGB").save("scan.jpg", quality=92)
open("scan.pdf", "wb").write(img2pdf.convert("scan.jpg"))
ocrmypdf.ocr("scan.pdf", "searchable.pdf", language="eng",
             jobs=1, force_ocr=True, progress_bar=False, optimize=0)
PY
pdftotext searchable.pdf - | head            # verify text is really there
```

**Movie → MP4, single-threaded (the *only* recipe that fits the box)**
```bash
ulimit -s 2048
ffmpeg -hide_banner -loglevel error -threads 1 -filter_threads 1 \
       -filter_complex_threads 1 -i in.mov -vf scale=640:-2 \
       -c:v libx264 -preset veryfast -crf 28 \
       -x264-params "threads=1:lookahead_threads=1:sync-lookahead=0:sliced-threads=0:rc-lookahead=0" \
       -movflags +faststart out.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 out.mp4   # verify
```
> libx264 ignores `-threads 1` for its own pool and dies with
> `x264 [error]: malloc … failed` above ~320×240. Always pass `-x264-params threads=1`,
> keep the frame small, or use `-c:v mpeg4`/`mpeg2video`/`mjpeg` for larger frames.

> ALWAYS `present_file` the finished deliverable before your last message, and
> verify the output (page count, file size, extracted text) — never claim success
> without checking.

---

## How these were verified

Every snippet and edge case above was executed inside a container matching the
runtime target (0.2 vCPU, 512 MB, 388 MB `RLIMIT_AS`, 64 MB `/tmp`):

```bash
docker run --rm --cpus=0.2 --memory=512m --memory-swap=512m \
  --security-opt seccomp=unconfined \
  --tmpfs /workspace:size=256m --tmpfs /tmp:size=64m,mode=1777 \
  agent-sandbox:latest bash -lc '
    cd /workspace; ulimit -v 397312; ulimit -s 2048
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
    python3 - <<"PY"
# paste a snippet here
PY'
```

Reproduce any claim with that command before trusting it on a new host; the
borderline cases (ffmpeg/libx264, moviepy) can be load- and ASLR-sensitive.
