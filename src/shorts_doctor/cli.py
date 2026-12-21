"""Command-line interface for Shorts Doctor."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .core import (
    Report, check_audio_levels, check_captions, check_probe, check_script,
    check_voice_stem, fix_audio, parse_captions, probe_media,
)


def _emit(report: Report, as_json: bool) -> None:
    print(json.dumps(report.to_dict(), indent=2) if as_json else report.render())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="shorts-doctor",
        description="Pre-publish quality checks for vertical short videos: "
                    "loudness, sample-rate traps, silence gaps, caption timing, script length.")
    parser.add_argument("--version", action="version", version=f"shorts-doctor {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Check a video/audio file (optionally with captions + script).")
    p_check.add_argument("media", type=Path)
    p_check.add_argument("--captions", type=Path, help="SRT or WebVTT file.")
    p_check.add_argument("--script", type=Path, help="Plain-text voiceover script.")
    p_check.add_argument("--voice", type=Path,
                         help="Narration stem file, verified on its own before the mix can hide it.")
    p_check.add_argument("--max-duration", type=float, default=60.0)
    p_check.add_argument("--generic", action="store_true",
                         help="Skip the fact-Short number-hook check.")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--strict", action="store_true", help="Warnings also fail (exit 1).")

    p_cap = sub.add_parser("captions", help="Check an SRT/WebVTT file on its own.")
    p_cap.add_argument("captions", type=Path)
    p_cap.add_argument("--json", action="store_true")
    p_cap.add_argument("--strict", action="store_true")

    p_script = sub.add_parser("script", help="Check a voiceover script's length and hook.")
    p_script.add_argument("script", type=Path)
    p_script.add_argument("--wpm", type=int, default=140)
    p_script.add_argument("--generic", action="store_true")
    p_script.add_argument("--json", action="store_true")
    p_script.add_argument("--strict", action="store_true")

    p_fix = sub.add_parser("fix-audio",
                           help="Normalise loudness safely (loudnorm + resample to 44.1 kHz).")
    p_fix.add_argument("source", type=Path)
    p_fix.add_argument("output", type=Path)
    p_fix.add_argument("--target-lufs", type=float, default=-16.0)

    args = parser.parse_args(argv)
    try:
        if args.command == "fix-audio":
            result = fix_audio(args.source, args.output, args.target_lufs)
            print(f"Wrote {result['output']} — {result['sample_rate']} Hz"
                  + (f", {result['lufs']:.1f} LUFS" if "lufs" in result else ""))
            return 0

        if args.command == "captions":
            report = Report(str(args.captions))
            check_captions(parse_captions(args.captions.read_text(encoding="utf-8")), report)
        elif args.command == "script":
            report = Report(str(args.script))
            check_script(args.script.read_text(encoding="utf-8"), report,
                         words_per_minute=args.wpm, expect_number_hook=not args.generic)
        else:  # check
            report = Report(str(args.media))
            duration = check_probe(probe_media(args.media), report, max_duration=args.max_duration)
            check_audio_levels(args.media, report)
            if args.voice:
                check_voice_stem(args.voice, report, media_duration=duration)
            if args.captions:
                check_captions(parse_captions(args.captions.read_text(encoding="utf-8")),
                               report, media_duration=duration)
            if args.script:
                check_script(args.script.read_text(encoding="utf-8"), report,
                             expect_number_hook=not args.generic)
        _emit(report, args.json)
        return report.exit_code(strict=args.strict)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"shorts-doctor: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
