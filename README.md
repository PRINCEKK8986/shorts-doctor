# Shorts Doctor 🩺

**Pre-publish quality checks for vertical short videos** — YouTube Shorts,
Reels, TikTok. Zero Python dependencies; media checks use FFmpeg.

It exists because of a real shipped bug: a Short went out with its voiceover
effectively inaudible. The cause was FFmpeg's `loudnorm` filter quietly
upsampling audio to **192 kHz**; a later pipeline stage assuming 44.1 kHz
stretched and buried the voice under the music. Levels on paper looked fine.
Nobody could hear the narration. Shorts Doctor checks the things a creator
actually experiences before publishing, so that class of bug fails loudly
*before* upload instead of in the comments.

## What it checks

**Media** (`check video.mp4`)
- Vertical 9:16, at least 720×1280, duration against your target
- Audio present, and sample rate sane — **192 kHz is a hard fail** with an
  explanation of the loudnorm trap
- Integrated loudness (LUFS) and true peak, measured with FFmpeg `loudnorm`
- Long near-silent gaps where viewers swipe away
- With `--voice voice.wav`: the narration stem verified **on its own**
  (sample rate, duration vs the video, loudness) — a final mix can measure
  fine while the voice inside it is stretched or buried

**Captions** (`--captions subs.srt`, SRT or WebVTT)
- First caption on screen early (the hook shouldn't be silent)
- Overlaps, long gaps, captions running past the end of the media
- Reading speed in characters/second (≤20 comfortable, >25 unreadable)
- Over-long lines that die under phone safe-zone overlays

**Script** (`--script script.txt`)
- Word count → estimated speaking time (default 140 wpm, `--wpm` to change)
- A concrete number in the opening hook (fact-Short style; `--generic` skips)

**Fix** (`fix-audio in.wav out.wav`)
- Loudness-normalises to −16 LUFS the safe way:
  `loudnorm=...,aresample=44100` + `-ar 44100`, then verifies the output
  really is 44.1 kHz. Never overwrites an existing file.

## Quick start

Requires Python 3.10+ and [FFmpeg](https://ffmpeg.org/download.html)
(`ffmpeg`/`ffprobe` on PATH) for media checks. Caption/script checks need
only Python.

```bash
git clone <this-repo>
cd shorts-doctor
pip install -e .

shorts-doctor check video.mp4 --captions subs.srt --script script.txt
shorts-doctor captions subs.srt
shorts-doctor script script.txt
shorts-doctor fix-audio voice.wav voice-fixed.wav
```

Try it on the bundled examples (no media file needed):

```bash
shorts-doctor captions examples/sample.srt
shorts-doctor script examples/sample-script.txt
```

Example output:

```
Shorts Doctor — video.mp4

[OK  ] Duration 44.0s.
[OK  ] Vertical 9:16 at 720x1280.
[FAIL] Audio sample rate is 192 kHz — the FFmpeg loudnorm trap.
       fix: loudnorm upsamples to 192 kHz; downstream tools assuming
       44.1 kHz stretch and bury the voice. ...
[OK  ] Loudness -16.2 LUFS — in the healthy Shorts range.

Verdict: FAIL (3 ok, 0 warnings, 1 failures)
```

## Exit codes (CI-friendly)

| Code | Meaning |
|------|---------|
| 0 | Pass (warnings allowed) |
| 1 | Warnings, only with `--strict` |
| 2 | Failures, or the check couldn't run |

Add `--json` for machine-readable output.

## Roadmap / good first issues

- [ ] ASS/SSA caption support
- [ ] Safe-zone overlay check (caption position vs Shorts/Reels UI)
- [ ] Batch mode: check a whole folder of scheduled Shorts
- [ ] Voice-vs-music balance estimate (speech band energy)
- [ ] First-frame hook text detection (OCR, optional dependency)
- [ ] Windows/macOS install notes and prebuilt binaries

See [CONTRIBUTING.md](CONTRIBUTING.md) — small, real fixes welcome.

## License

MIT — see [LICENSE](LICENSE).
