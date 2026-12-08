# pydub — `from pydub import AudioSegment`

High-level audio slicing, concatenation and format conversion; uses ffmpeg for
anything that is not WAV.

| | |
|---|---|
| **Version** | 0.25.1 |
| **Import** | `from pydub import AudioSegment` |
| **Needs** | system ffmpeg (`/usr/bin/ffmpeg`); libmp3lame for MP3 |
| **Best for** | quick cuts, joins, gain, fades |

## Quick start
```python
from pydub import AudioSegment
seg = AudioSegment.silent(duration=200)
seg.export("c.wav", format="wav")
print(len(AudioSegment.from_wav("c.wav")))     # 200   (milliseconds)
```
Note: pydub has **no `__version__`** — use `importlib.metadata.version("pydub")`
(`'0.25.1'`).

## Common tasks
- **Load** — `AudioSegment.from_file("in.mp3")`, `from_wav(...)`, `from_mp3(...)`
- **Slice** — `first = seg[:100]`, `second = seg[100:200]`
- **Concatenate** — `seg_a + seg_b`
- **Gain / fades** — `seg + 6` (dB), `seg.fade_in(50).fade_out(50)`
- **Speed / pitch** — `seg.speedup(playback_speed=1.25)`
- **Resample / mixdown** — `seg.set_frame_rate(16000).set_channels(1)`
- **Export MP3** (see the sandbox fix below):
```python
seg.export("c.mp3", format="mp3", parameters=["-threads", "1"])   # 879 bytes
```
- **Pick the ffmpeg** — pydub finds `ffmpeg`/`avconv` on `PATH`
  (`AudioSegment.converter` defaults to `"ffmpeg"`). To force a binary, set
  `AudioSegment.converter = "/usr/bin/ffmpeg"`.

## Verified operations
```python
from pydub import AudioSegment
seg = AudioSegment.silent(duration=300)

head, tail = seg[:100], seg[100:200]      # slices stay in milliseconds
print(len(head), len(tail), len(head + tail))   # 100 200 200

loud  = seg.apply_gain(6)                 # +6 dB (same as `seg + 6`)
fast  = seg.speedup(playback_speed=1.25)  # shorter, higher pitch
faded = seg.fade_in(50).fade_out(50)
mono  = seg.set_frame_rate(16000).set_channels(1)
```
Slicing, concatenation (`+`), `apply_gain`, `speedup`, `fade_in`/`fade_out`,
`set_frame_rate` and `set_channels` all operate on the in-memory PCM.

## Edge cases in this sandbox
- **MP3 export hits the thread-stack trap (GOTCHA #2).** At AS 388 MB with the default
  8 MB stacks it fails with `CouldntEncodeError`
  (`pthread_create ... Resource temporarily unavailable`). Fix — do **both**:
  - run the shell/job under `ulimit -s 2048`, and
  - pass `parameters=["-threads", "1"]` to `export(...)`.
  Verified: `ulimit -s 2048` + `parameters=["-threads","1"]` → 879-byte MP3.
- **WAV is handled in-process** (no ffmpeg), so `from_wav`/`export(..., format="wav")`
  work without any of the above. Other formats shell out to ffmpeg.
- **Memory: `AudioSegment` decodes an entire file to raw PCM in RAM.** At AS ≈ 388 MB a
  long file raises `MemoryError`. Keep clips short, or load then slice and delete.
  Rough numbers: 1 min of 44.1 kHz stereo 16-bit ≈ 10.6 MB.
- **Disk.** `/tmp` is a **64 MB tmpfs**, `RLIMIT_FSIZE` is **2 GiB** — write outputs into
  the workspace, not `/tmp`.
- **0.2 vCPU.** Serialize conversions; ffmpeg's own threads must stay pinned.

## Pitfalls
- A missing ffmpeg surfaces as `CouldntEncodeError` / `FileNotFoundError` — the message
  usually buries the real ffmpeg stderr. Reproduce the same command directly with
  `/usr/bin/ffmpeg` to see it.
- `export(...)` returns the file handle; close it (or use it as a context manager) before
  reading the file back.
- `+ 6` adds **dB**, not amplitude — `seg.apply_gain(6)` is the explicit form.
- Always verify the result (`os.path.getsize(...) > 0` and, for audio, `ffprobe` the
  duration).

## See also
- `ffmpeg-python.md` — the `-threads 1` / `ulimit -s 2048` rules behind the MP3 fix
- `moviepy.md` — video editing, audio via `clip.audio`
- `imageio-ffmpeg.md` — bundled ffmpeg if the system one is unavailable
- `imageio.md` — frame-level media IO
