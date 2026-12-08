# ffmpeg-python — `import ffmpeg`

Builds ffmpeg command lines as Python objects; it only assembles `argv` — `.run()`
actually shells out to the **system** ffmpeg.

| | |
|---|---|
| **Version** | 0.2.0 |
| **Import** | `import ffmpeg` |
| **Needs** | system `ffmpeg`/`ffprobe` (`/usr/bin/ffmpeg`, 7.1.6) |
| **Best for** | composing non-trivial ffmpeg filter graphs in Python |

## Quick start
```python
import ffmpeg
print(ffmpeg.input("in.mp4").output("out.mp4").get_args())
```
→ `['-i', 'in.mp4', 'out.mp4']` — `.get_args()` only builds the argv; nothing runs yet.

## Common tasks
- **Run a conversion** — call `.run()` (nothing happens without it):
```python
import ffmpeg
ffmpeg.input("in.mp4").output("out.mp4", vcodec="libx264") \
      .overwrite_output().run(quiet=True)
```
- **Always pin threads** — ffmpeg spawns OS threads, so add global args:
```python
ffmpeg.input("in.mp4").output("out.mp4") \
      .global_args("-threads", "1").overwrite_output().run(quiet=True)
```
- **Scale / re-encode** —
  `ffmpeg.input("in.mov").filter("scale", 1280, -2).output("out.mp4", crf=28, preset="veryfast").run()`
- **Extract audio** —
  `ffmpeg.input("in.mp4").output("out.mp3", acodec="libmp3lame", threads=1).run()`
- **Probe metadata** — `ffmpeg.probe("in.mp4")["format"]["duration"]`
- **Use the bundled ffmpeg** — pass `cmd=imageio_ffmpeg.get_ffmpeg_exe()`; note the
  bundled build is **flakier** here than the system one (see `imageio-ffmpeg.md`).

## Direct ffmpeg CLI (verified, copy-paste ready)

ffmpeg-python is a thin wrapper; the CLI is often simpler and just as sandbox-safe.
This pipeline — video+audio → scaled MP4 → MP3 → PNG frames — was verified:

```bash
ulimit -s 2048                    # REQUIRED before any ffmpeg (thread stacks)
ffmpeg -hide_banner -loglevel error -threads 1 -filter_threads 1 \
  -f lavfi -i "testsrc=size=128x96:rate=10:duration=2" \
  -f lavfi -i "sine=frequency=440:duration=2" \
  -vf scale=64:-2 -crf 30 -preset veryfast -pix_fmt yuv420p \
  -c:a aac -shortest -y clip.mp4          # -> 21828 bytes

ffmpeg -threads 1 -i clip.mp4 -vn -c:a libmp3lame -threads 1 -y clip.mp3   # 16838 bytes
ffmpeg -threads 1 -i clip.mp4 -vf fps=1 frame_%02d.png                     # frame_01.png, frame_02.png
ffprobe -v error -show_entries format=duration -of csv=p=0 clip.mp4       # 2.000000
```

## libx264 needs its own thread pins

`-threads 1` is **not enough** for H.264 at moderate resolution: x264 sizes its own
thread pool from the host core count and still exhausts the 388 MB AS cap —
`x264 [error]: malloc of size N failed` / `Error while opening encoder`. ffmpeg then
exits **rc 0 or 187 with a 0-byte output** (silent failure). Verified boundaries at
AS 388 MB with `ulimit -s 2048`:

| Encode | Result |
|---|---|
| 320x240 `libx264` `-threads 1 -filter_threads 1` | OK |
| 480x360 `libx264 -preset ultrafast` | OK |
| 480x360 `libx264 -preset veryfast` | **fails** (needs the pins) |
| 640x480 `libx264` without pins | **fails** (rc 187, 0 bytes) |
| 640x480 `libx264` **with** `-x264-params` below | **OK** (~9.8 KB) |
| 640x480 `-c:v mpeg2video` / `-c:v mjpeg` (no x264) | OK |

Robust video recipe (verified transcode, rc 0, non-empty output):

```bash
ulimit -s 2048
ffmpeg -hide_banner -loglevel error -threads 1 -filter_threads 1 -filter_complex_threads 1 \
  -i in.mov -vf scale=640:-2 \
  -c:v libx264 -preset veryfast -crf 28 \
  -x264-params "threads=1:lookahead_threads=1:sync-lookahead=0:sliced-threads=0:rc-lookahead=0" \
  -movflags +faststart out.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 out.mp4   # verify non-empty
```
- Pin x264 via `-x264-params "threads=1:lookahead_threads=1:sync-lookahead=0:sliced-threads=0:rc-lookahead=0"`.
- Or **avoid x264** for quick jobs: `-c:v mpeg2video` or `-c:v mjpeg` encode 640x480
  with just `-threads 1 -filter_threads 1` (`mpeg4` was flaky). Keep `-threads 1`.

## Edge cases in this sandbox
- **Thread-stack trap (GOTCHA #2).** Any ffmpeg process must run after
  `ulimit -s 2048` **and** with `-threads 1 -filter_threads 1` (add
  `-filter_complex_threads 1`). Otherwise: `pthread_create() failed: Resource
  temporarily unavailable` (rc 245) or a silent 0-byte/truncated file. The same
  `ulimit -s 2048` rule applies to **pandoc** and any other thread-spawning binary
  (`pandoc: failed to create OS thread: Cannot allocate memory`). `ulimit -s` is a
  shell builtin — run it in the same `bash -lc` job, or set
  `resource.setrlimit(resource.RLIMIT_STACK, (2<<20,)*2)` before `.run()`.
- **Input via a pipe is more fragile than a file.** Feeding rawvideo through stdin
  (as moviepy does) failed at 640x480 even when the identical file-input command
  succeeded. Prefer file inputs; if you must pipe, add the full x264 pins.
- **Address-space cap.** `RLIMIT_AS ≈ 388 MB`. Big filter graphs fail — downscale in
  steps, one pipeline per process.
- **Disk.** `/tmp` is a **64 MB tmpfs** and `RLIMIT_FSIZE` is **2 GiB**. Write
  finished media into the workspace (`$AGENT_WORKSPACE`), not `/tmp`.
- **0.2 vCPU.** Serialize; prefer `-preset veryfast`/`ultrafast` over `slow`.

## Pitfalls
- `.get_args()` / `.compile()` **do not execute** — no `.run()` means no output.
- Without `.overwrite_output()` (or `-y`), ffmpeg **prompts** and the job hangs.
- A failed run raises `ffmpeg._run.Error`; the reason lives in `.stderr` — capture it
  (`run(capture_stderr=True)`) while debugging instead of `quiet=True`.
- ffmpeg-python ships **no** ffmpeg binary. If ffmpeg is not on `PATH`, set `cmd=`.
- Always verify: `os.path.getsize(out) > 0` **and** `ffprobe ... format=duration`.

## See also
- `imageio-ffmpeg.md` — bundled static ffmpeg (`get_ffmpeg_exe()`)
- `moviepy.md` — higher-level video editing on top of ffmpeg
- `pydub.md` — high-level audio cut/join/convert
- `imageio.md` — frame-level video IO
