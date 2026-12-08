# imageio-ffmpeg — `import imageio_ffmpeg`

Ships a **bundled static ffmpeg binary** so Python can encode/decode video without
relying on the system one.

| | |
|---|---|
| **Version** | 0.8.2 |
| **Import** | `import imageio_ffmpeg` |
| **Needs** | — (self-contained; bundles ffmpeg) |
| **Best for** | a known-good ffmpeg path, simple frame read/write |

## Quick start
```python
import imageio_ffmpeg
print(imageio_ffmpeg.get_ffmpeg_exe())
# /usr/local/lib/python3.12/site-packages/imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v9.0.2
```
`imageio_ffmpeg.__version__` works (`'0.8.2'`); the system ffmpeg is separate at
`/usr/bin/ffmpeg` (7.1.6).

## Common tasks
- **Write frames** (a generator you prime, then `send` frames into):
```python
import imageio_ffmpeg, numpy as np
w = imageio_ffmpeg.write_frames("iio.mp4", (32, 32), fps=8)
w.send(None)                                   # prime the generator
for _ in range(8):
    w.send((np.random.rand(32, 32, 3) * 255).astype("uint8"))
w.close()                                      # 9839 bytes
```
  The default codec here is `libopenh264` — it prints profile warnings but works.
  Force x264 with `codec="libx264"` if you need it.
- **Read frames** (generator; verified recipe):
```python
gen = imageio_ffmpeg.read_frames("iio.mp4", pix_fmt="rgb24",
                                 input_params=["-threads", "1"],
                                 output_params=["-threads", "1", "-filter_threads", "1"])
meta = next(gen)
print(meta["size"], meta["fps"])               # (64, 64) 8.0
print(sum(1 for _ in gen))                     # 8
```
- **Call the binary directly** (bypass the wrappers):
```python
import subprocess, imageio_ffmpeg
exe = imageio_ffmpeg.get_ffmpeg_exe()
subprocess.run([exe, "-threads", "1", "-filter_threads", "1",
                "-i", "in.mp4", "-c:v", "libx264", "-x264-params", "threads=1",
                "-y", "out.mp4"], check=True)
```
- **Version** — `importlib.metadata.version("imageio-ffmpeg")` in addition to `__version__`.

## Edge cases in this sandbox
- **This bundled ffmpeg is the *flakier* one here.** moviepy and imageio default to it;
  it frequently fails to encode through a stdin pipe with
  `pthread_create() failed: Resource temporarily unavailable`, then **exits rc 0 while
  writing a broken ~261-byte file**. The system `/usr/bin/ffmpeg` handled the same
  command fine. For real encodes, prefer the system binary or add the thread pins.
- **Thread-stack trap (GOTCHA #2).** Run after `ulimit -s 2048` and pass
  `-threads 1 -filter_threads 1`.
- **`read_frames` also needs the thread pins.** Without `input_params`/`output_params`
  above, decoding an H.264 mp4 fails with `OSError: Could not load meta information`
  (`swscaler ... Failed initializing scaling graph ... Resource temporarily unavailable`)
  even after `ulimit -s 2048`.
- **The frame writer is a generator that must be primed** (`send(None)`) and **closed**
  (`w.close()`) — otherwise the file is never flushed.
- **Memory.** One frame is `H*W*3` raw bytes; a whole video buffered into a list blows
  the `RLIMIT_AS ≈ 388 MB` cap. Stream frames.
- **Disk.** `/tmp` is a **64 MB tmpfs**, `RLIMIT_FSIZE` is **2 GiB** — write outputs into
  the workspace, not `/tmp`.

## Pitfalls
- Don't assume the bundled version matches the system ffmpeg (v9.0.2 vs 7.1.6) — encoder
  defaults differ (`libopenh264` vs `libx264`).
- `read_frames`/`write_frames` are generators; consuming only part of a reader leaves an
  ffmpeg process alive until it is garbage-collected — call `.close()` or exhaust it.
- Verify any written video before claiming success: check size **and** duration.

## See also
- `imageio.md` — `iio.imiter` video reading on top of this plugin
- `moviepy.md` — its default `FFMPEG_BINARY` is exactly this bundled binary
- `ffmpeg-python.md` — the X264 thread pins and CLI recipe
- `pydub.md` — audio-only work
