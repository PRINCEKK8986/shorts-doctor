# Contributing to Shorts Doctor

Thanks for helping creators ship Shorts people can actually hear.

## Ground rules

- **Zero runtime dependencies** is a feature. Python standard library plus
  FFmpeg (`ffmpeg`/`ffprobe`) only, unless a change is discussed in an issue
  first and the dependency is optional.
- Every check must explain *what a viewer experiences* and *how to fix it*,
  not just print a number.
- Never overwrite a user's file. Fixes write to a new path and verify the
  result (see `fix_audio`).
- Real bugs from real pipelines make the best checks. If a Short of yours
  shipped broken, that story belongs in the issue.

## Development

```bash
pip install -e .
python -m unittest discover -s tests -v
shorts-doctor captions examples/sample.srt
shorts-doctor script examples/sample-script.txt
```

Pure check functions take plain data (parsed captions, ffprobe JSON) so
tests run without media files or FFmpeg. Keep that pattern for new checks.

## Pull requests

- One fix or check per PR, with a test.
- New checks: severity (`pass`/`warn`/`fail`), a stable `code`, a plain
  message, and a `hint` a tired creator at 1 a.m. can act on.
- Caption/script formats: include a tiny sample file in `examples/`.

## Good first issues

See the roadmap in the README. ASS caption support, batch folder mode, and
install notes for Windows/macOS are all great starting points.
