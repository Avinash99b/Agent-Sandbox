# imageio — `import imageio.v3 as iio`

Uniform image / volume / video reader–writer; for video it delegates to an ffmpeg
plugin.

| | |
|---|---|
| **Version** | 2.38.2 |
| **Import** | `import imageio.v3 as iio` |
| **Needs** | an ffmpeg plugin for video (bundled via imageio-ffmpeg) |
| **Best for** | quick `imread`/`imwrite` and frame iteration |

## Quick start
```python
import imageio.v3 as iio, numpy as np
iio.imwrite("c.png", (np.random.rand(16, 16, 3) * 255).astype("uint8"))
print(iio.imread("c.png").shape)        # (16, 16, 3)
```

## Common tasks
- **Metadata** — `iio.immeta("c.png")`
- **Properties without decoding** — `iio.improps("c.png", index=None)`
- **Animated GIF** — `iio.imwrite("a.gif", frames, duration=100, loop=0)`
- **First frame only** (needs the same thread pins as the recipe below) —
  `iio.imread("iio.mp4", index=0, plugin="FFMPEG", input_params=["-threads","1"], output_params=["-threads","1","-filter_threads","1"])` → `(64, 64, 3)`
- **Iterate video frames** (verified recipe — see below):
```python
import imageio.v3 as iio
frames = list(iio.imiter("iio.mp4", plugin="FFMPEG",
                         input_params=["-threads", "1"],
                         output_params=["-threads", "1", "-filter_threads", "1"]))
print(len(frames), frames[0].shape)     # 8 (64, 64, 3)
```
- **Read video without `list()`** (keeps RAM flat) — iterate `iio.imiter(...)` directly.

## More verified calls
```python
import imageio.v3 as iio, numpy as np
iio.imwrite("c.png", (np.random.rand(16, 16, 3) * 255).astype("uint8"))

print(iio.improps("c.png").shape)          # (16, 16, 3)  (no pixel decode)
print(list(iio.immeta("c.png")))           # ['mode', 'shape']

frames = [(np.random.rand(16, 16, 3) * 255).astype("uint8") for _ in range(4)]
iio.imwrite("a.gif", frames, duration=100, loop=0)      # 4357 bytes
```
`improps` returns shape/dtype without decoding pixels (cheap); `immeta` returns the
format's metadata dict. For GIFs, `duration` is ms per frame and `loop=0` means
"forever".

## Edge cases in this sandbox
- **numpy import → pin OpenBLAS.** imageio imports numpy, so a bare `import imageio.v3`
  can abort the process unless the thread vars are set before Python starts:
  `export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1`.
- **Video needs an explicit ffmpeg plugin, and the plugin shells out to ffmpeg** — which
  hits the thread-stack trap (GOTCHA #2). Reading even a **64x64** mp4 failed with
  `OSError: Could not load meta information` (ffmpeg: `swscaler ... Failed initializing
  scaling graph (Resource temporarily unavailable)`) unless the thread pins were passed.
  Required, verified:
  - `ulimit -s 2048` in the shell, **and**
  - `input_params=["-threads","1"]`, `output_params=["-threads","1","-filter_threads","1"]`.
- **Don't buffer a whole video into a `list`** — decoded frames are raw arrays; a
  few hundred MB blows the `RLIMIT_AS ≈ 388 MB` cap with `MemoryError`. Stream.
- **Memory guard** — `Image.MAX_IMAGE_PIXELS`-style limits live in Pillow, not imageio;
  a large image read can still `MemoryError` first.
- **Disk.** `/tmp` is a **64 MB tmpfs**, `RLIMIT_FSIZE` is **2 GiB** — write outputs into
  the workspace (`$AGENT_WORKSPACE`), not `/tmp`.
- **Two ffmpegs.** imageio-ffmpeg bundles its own static ffmpeg (v9.0.2, more fragile
  here); the system one is `/usr/bin/ffmpeg` 7.1.6. See `imageio-ffmpeg.md`.

## Pitfalls
- Pass a `plugin=` explicitly (e.g. `"FFMPEG"`, `"pillow"`, `"PNG"`) to avoid
  format-detection warnings and surprises.
- A bad path raises (`FileNotFoundError`/`OSError`) — contrast OpenCV's `imread`,
  which returns `None`.
- `imageio.v2` is the legacy API; new code should use `imageio.v3`.
- Always verify a written video: check size **and** duration (`ffprobe`), not just that
  `imwrite` returned.

## See also
- `imageio-ffmpeg.md` — the bundled ffmpeg binary and `read_frames`/`write_frames`
- `ffmpeg-python.md` — the CLI recipe behind these pins
- `moviepy.md` — higher-level editing built on imageio + ffmpeg
- `../images/Pillow.md` — the raster-image toolkit imageio often uses
