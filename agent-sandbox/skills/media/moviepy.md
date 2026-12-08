# moviepy — `from moviepy.editor import ...`

Scriptable video editing (cut, concat, text, effects) built on ffmpeg + numpy.

| | |
|---|---|
| **Version** | 1.0.3 |
| **Import** | `from moviepy.editor import ColorClip, VideoFileClip` |
| **Needs** | ffmpeg, imageio, numpy |
| **Best for** | effectful editing, titles, overlays, GIFs |

> **Read this first.** In this sandbox moviepy's video writer is unreliable: it
> defaults to a **bundled ffmpeg that fails here**, and even with the system ffmpeg
> it can report success while writing a broken/0-byte file. Set `FFMPEG_BINARY`,
> pass `threads=1`, and **always verify the output**.

## Quick start
```python
from moviepy.editor import ColorClip
clip = ColorClip((64, 64), color=(0, 255, 0), duration=1)
clip.write_videofile("mv.mp4", fps=8, logger=None, audio=False, threads=1)
```
The call above returns without error — **but check it**: the default config produced
a broken 261-byte file (`ffprobe` reports `duration=N/A`). See the fix below.

## Common tasks
- **Read / cut** — `VideoFileClip("in.mp4").subclip(0, 2)`
- **Concatenate** — `concatenate_videoclips([a, b])`
- **Overlay text** — `TextClip(...).set_position(("center", "bottom")).set_duration(2)`
  then `CompositeVideoClip([clip, txt])`
- **Resize** — `clip.resize(0.5)` or `clip.resize(width=320)`
- **GIF (reliable!)** — `clip.write_gif("mv.gif", fps=6)` — uses imageio, no ffmpeg
  encode; 320x240 verified → 520 bytes.
- **Audio (reliable to WAV)** —
  `AudioClip(lambda t: 0.0, duration=0.5, fps=8000).write_audiofile("mv.wav", logger=None, codec="pcm_s16le")`
  (84 bytes). Writing MP3 via `clip.audio.write_audiofile("a.mp3")` shells out to
  libmp3lame and can hit the same thread-stack trap — pin it or export MP3 with pydub.

## Make video encoding work

1. **Point moviepy at the system ffmpeg** (its default is the bundled
   imageio-ffmpeg v9.0.2, which fails here):
```bash
export FFMPEG_BINARY=/usr/bin/ffmpeg     # BEFORE importing moviepy
```
2. **Pin threads and x264**, and verify:
```python
import os
from moviepy.editor import ColorClip
XP = "threads=1:lookahead_threads=1:sync-lookahead=0:sliced-threads=0:rc-lookahead=0"
ColorClip((640, 480), color=(0, 128, 255), duration=1).write_videofile(
    "mv.mp4", fps=8, logger=None, audio=False, threads=1,
    ffmpeg_params=["-filter_threads", "1", "-filter_complex_threads", "1",
                   "-x264-params", XP])
assert os.path.getsize("mv.mp4") > 0
```
3. **Still flaky at ≥320x240 — validate and retry.** Even with all the above,
   320x240 succeeded ~2 of 3 runs and 640x480 ~1 of 3. Verify with
   `ffprobe -v error -show_entries format=duration -of csv=p=0 mv.mp4` (a good file
   prints the duration; a broken one prints `N/A`), then re-run.
4. **Most reliable route: render frames, encode with the system ffmpeg CLI**
   (file input, not the rawvideo pipe):
```bash
ulimit -s 2048
mkdir -p frames
python3 - <<'PY'
from moviepy.editor import ColorClip
ColorClip((640, 480), color=(0, 128, 255), duration=1).write_images_sequence(
    "frames/f%04d.png", fps=8, logger=None)
PY
ffmpeg -hide_banner -loglevel error -threads 1 -filter_threads 1 -filter_complex_threads 1 \
  -framerate 8 -i frames/f%04d.png -c:v libx264 -preset veryfast -crf 28 -pix_fmt yuv420p \
  -x264-params "threads=1:lookahead_threads=1:sync-lookahead=0:sliced-threads=0:rc-lookahead=0" \
  -y out.mp4        # verified: 640x480 -> 2081 bytes, duration 1.0
```

## Edge cases in this sandbox
- **Bundled ffmpeg is broken here.** moviepy's default (`FFMPEG_BINARY='ffmpeg-imageio'`)
  is `/usr/local/.../imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v9.0.2`; it fails to
  encode through moviepy's rawvideo pipe (`pthread_create() failed: Resource
  temporarily unavailable`) and **exits rc 0 writing a ~261-byte file**. Fix:
  `export FFMPEG_BINARY=/usr/bin/ffmpeg`.
- **`threads=1` is mandatory.** Omit it and ffmpeg's threads blow the AS cap; moviepy
  swallows the error. The parent-supplied minimal form
  `ffmpeg_params=["-x264-params","threads=1"]` did **not** reliably work at 640x480 in
  my tests — use the fuller `ffmpeg_params` above plus `FFMPEG_BINARY`.
- **`logger=None` hides errors.** Use `logger="bar"` (or the default) when debugging.
- **numpy import → pin OpenBLAS** or the process aborts:
  `export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1` before Python.
- **ffmpeg needs `ulimit -s 2048`** in the same shell (thread stacks).
- **Disk.** `/tmp` is a 64 MB tmpfs; `RLIMIT_FSIZE` is 2 GiB — write video into the
  workspace, not `/tmp`.
- **0.2 vCPU.** `AudioClip` with a per-sample Python callable is very slow; keep clips short.

## Pitfalls
- `write_videofile` reporting success is **not** proof of success — always
  `os.path.getsize(...) > 0` **and** `ffprobe` a duration.
- A clip needs a duration (`duration=` or `set_duration`) before writing.
- `write_images_sequence` will **not** create the target directory — `mkdir -p` first.
- `TextClip` renders via ImageMagick; if it errors on fonts, pass an explicit DejaVu TTF
  from `/usr/share/fonts/truetype/dejavu/`.

## See also
- `ffmpeg-python.md` — the argv the CLI recipe is built from
- `imageio-ffmpeg.md` — the bundled ffmpeg moviepy normally uses
- `imageio.md` — frame IO behind `write_gif`
- `pydub.md` — simpler audio-only editing
