"""Core checks for Shorts Doctor.

Everything here is standard-library only. Media probing shells out to
ffprobe/ffmpeg when available; caption and script checks work anywhere.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

PASS, WARN, FAIL, INFO = "pass", "warn", "fail", "info"


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    hint: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Report:
    target: str
    issues: list[Issue] = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    def add(self, severity: str, code: str, message: str, hint: str = "") -> None:
        self.issues.append(Issue(severity, code, message, hint))

    @property
    def worst(self) -> str:
        order = {PASS: 0, INFO: 1, WARN: 2, FAIL: 3}
        return max((i.severity for i in self.issues), key=lambda s: order[s], default=PASS)

    def exit_code(self, strict: bool = False) -> int:
        if self.worst == FAIL:
            return 2
        if strict and self.worst == WARN:
            return 1
        return 0

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "verdict": self.worst,
            "facts": self.facts,
            "issues": [i.to_dict() for i in self.issues],
        }

    def render(self) -> str:
        icons = {PASS: "OK  ", INFO: "INFO", WARN: "WARN", FAIL: "FAIL"}
        lines = [f"Shorts Doctor — {self.target}", ""]
        for issue in self.issues:
            lines.append(f"[{icons[issue.severity]}] {issue.message}")
            if issue.hint and issue.severity in (WARN, FAIL):
                lines.append(f"       fix: {issue.hint}")
        counts = {s: sum(1 for i in self.issues if i.severity == s) for s in (PASS, WARN, FAIL)}
        lines += ["", f"Verdict: {self.worst.upper()} "
                      f"({counts[PASS]} ok, {counts[WARN]} warnings, {counts[FAIL]} failures)"]
        return "\n".join(lines)


# ---------------------------------------------------------------- captions

@dataclass
class Caption:
    start: float
    end: float
    text: str

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def cps(self) -> float:
        """Characters per second — the standard caption readability metric."""
        plain = re.sub(r"<[^>]+>", "", self.text).replace("\n", " ")
        return len(plain) / self.duration if self.duration > 0 else float("inf")


_TS = re.compile(
    r"(?P<h>\d+):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{1,3})"
    r"|(?P<m2>\d{1,2}):(?P<s2>\d{2})[,.](?P<ms2>\d{1,3})"
)


def _timestamp(value: str) -> float:
    match = _TS.fullmatch(value.strip())
    if not match:
        raise ValueError(f"bad timestamp: {value!r}")
    g = match.groupdict()
    if g["h"] is not None:
        return int(g["h"]) * 3600 + int(g["m"]) * 60 + int(g["s"]) + int(g["ms"].ljust(3, "0")) / 1000
    return int(g["m2"]) * 60 + int(g["s2"]) + int(g["ms2"].ljust(3, "0")) / 1000


def parse_captions(text: str) -> list[Caption]:
    """Parse SRT or WebVTT content into captions."""
    captions: list[Caption] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines or lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        timing = next((ln for ln in lines if "-->" in ln), None)
        if timing is None:
            continue
        start_raw, _, rest = timing.partition("-->")
        end_raw = rest.strip().split()[0]
        body = lines[lines.index(timing) + 1:]
        captions.append(Caption(_timestamp(start_raw), _timestamp(end_raw), "\n".join(body)))
    return captions


def check_captions(captions: list[Caption], report: Report,
                   media_duration: float | None = None) -> None:
    if not captions:
        report.add(FAIL, "captions.empty", "No captions found in file.")
        return
    report.facts["caption_count"] = len(captions)

    if captions[0].start > 1.5:
        report.add(WARN, "captions.late_hook",
                   f"First caption starts at {captions[0].start:.1f}s — the hook is silent on screen.",
                   "Start the first caption within ~0.5s so frame 0 already says something.")
    else:
        report.add(PASS, "captions.hook", f"First caption at {captions[0].start:.1f}s.")

    for prev, cur in zip(captions, captions[1:]):
        if cur.start < prev.end:
            report.add(FAIL, "captions.overlap",
                       f"Caption at {cur.start:.1f}s overlaps the previous one (ends {prev.end:.1f}s).")
        elif cur.start - prev.end > 2.0:
            report.add(WARN, "captions.gap",
                       f"{cur.start - prev.end:.1f}s caption gap after {prev.end:.1f}s.")

    fast = [c for c in captions if c.cps > 25]
    brisk = [c for c in captions if 20 < c.cps <= 25]
    if fast:
        report.add(FAIL, "captions.too_fast",
                   f"{len(fast)} caption(s) above 25 chars/sec — unreadable at Shorts speed.",
                   "Split long lines or give them more screen time.")
    elif brisk:
        report.add(WARN, "captions.brisk",
                   f"{len(brisk)} caption(s) at 20-25 chars/sec — fast but survivable.")
    else:
        report.add(PASS, "captions.readable", "Caption reading speed is comfortable (≤20 chars/sec).")

    long_lines = [c for c in captions if any(len(ln) > 42 for ln in c.text.split("\n"))]
    if long_lines:
        report.add(WARN, "captions.long_line",
                   f"{len(long_lines)} caption(s) have a line over 42 characters.",
                   "Short lines survive phone screens and safe-zone overlays better.")

    if media_duration and captions[-1].end > media_duration + 0.5:
        report.add(FAIL, "captions.past_end",
                   f"Last caption ends at {captions[-1].end:.1f}s but media is {media_duration:.1f}s.")


# ------------------------------------------------------------------- script

def check_script(text: str, report: Report, words_per_minute: int = 140,
                 expect_number_hook: bool = True) -> None:
    words = re.findall(r"\S+", text)
    report.facts["script_words"] = len(words)
    seconds = len(words) / words_per_minute * 60
    report.facts["script_est_seconds"] = round(seconds, 1)
    if seconds > 60:
        report.add(WARN, "script.long",
                   f"Script is {len(words)} words ≈ {seconds:.0f}s at {words_per_minute} wpm — over a classic 60s Short.",
                   "Cut words, not pauses. Aim for roughly 90-115 words for a 40s video.")
    elif seconds < 15:
        report.add(WARN, "script.short",
                   f"Script is only {len(words)} words ≈ {seconds:.0f}s — very thin for a fact Short.")
    else:
        report.add(PASS, "script.length",
                   f"Script {len(words)} words ≈ {seconds:.0f}s at {words_per_minute} wpm.")

    if expect_number_hook:
        hook = " ".join(words[:14])
        if re.search(r"\d", hook):
            report.add(PASS, "script.hook_number", "Hook contains a concrete number in the first 14 words.")
        else:
            report.add(WARN, "script.hook_number",
                       "No concrete number in the first 14 words of the script.",
                       "Fact Shorts hold viewers with a paradox number up front, e.g. '240 km/h se 0, sirf 2 second?' "
                       "Use --generic if your format doesn't need one.")


# -------------------------------------------------------------------- media

def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def probe_media(path: Path) -> dict:
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe not found — install FFmpeg to check media files.")
    proc = _run(["ffprobe", "-v", "quiet", "-print_format", "json",
                 "-show_format", "-show_streams", str(path)])
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe could not read {path}: {proc.stderr.strip()[:200]}")
    return json.loads(proc.stdout)


def check_probe(probe: dict, report: Report, max_duration: float = 60.0) -> float | None:
    """Pure checks over ffprobe JSON (kept separate so tests need no media)."""
    fmt = probe.get("format", {})
    duration = float(fmt["duration"]) if fmt.get("duration") else None
    if duration:
        report.facts["duration_s"] = round(duration, 2)
        if duration > max_duration:
            report.add(WARN, "media.long",
                       f"Duration {duration:.1f}s exceeds {max_duration:.0f}s target.")
        else:
            report.add(PASS, "media.duration", f"Duration {duration:.1f}s.")

    streams = probe.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if video:
        w, h = int(video.get("width", 0)), int(video.get("height", 0))
        report.facts["resolution"] = f"{w}x{h}"
        if h <= w:
            report.add(FAIL, "media.not_vertical", f"Video is {w}x{h} — not vertical.")
        elif abs(w / h - 9 / 16) > 0.03:
            report.add(WARN, "media.aspect", f"Aspect {w}:{h} is vertical but not 9:16.")
        else:
            report.add(PASS, "media.aspect", f"Vertical 9:16 at {w}x{h}.")
        if w < 720 or h < 1280:
            report.add(WARN, "media.resolution",
                       f"Resolution {w}x{h} is below 720x1280 — will look soft full-screen.")
    else:
        report.add(INFO, "media.no_video", "No video stream (audio-only file).")

    if not audio:
        report.add(FAIL, "media.no_audio", "No audio stream — a Short with no voice ships silent.")
        return duration

    rate = int(audio.get("sample_rate", 0))
    report.facts["sample_rate"] = rate
    if rate == 192000:
        report.add(FAIL, "audio.sample_rate_192k",
                   "Audio sample rate is 192 kHz — the FFmpeg loudnorm trap.",
                   "loudnorm upsamples to 192 kHz; downstream tools assuming 44.1 kHz stretch and bury "
                   "the voice. End the filter chain with aresample=44100 and export with -ar 44100, "
                   "or run: shorts-doctor fix-audio in.wav out.wav")
    elif rate not in (44100, 48000):
        report.add(WARN, "audio.sample_rate",
                   f"Audio sample rate is {rate} Hz — prefer 44100 or 48000 for platform uploads.")
    else:
        report.add(PASS, "audio.sample_rate", f"Audio sample rate {rate} Hz.")
    return duration


def measure_loudness(path: Path) -> dict:
    """Integrated loudness (LUFS) + true peak via FFmpeg's loudnorm analysis."""
    proc = _run(["ffmpeg", "-hide_banner", "-i", str(path), "-vn",
                 "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    match = re.search(r"\{\s*\"input_i\".*?\}", proc.stderr, re.S)
    if not match:
        return {}
    data = json.loads(match.group(0))
    return {"lufs": float(data["input_i"]), "true_peak_db": float(data["input_tp"])}


def measure_silence(path: Path, threshold_db: float = -45.0, min_gap: float = 1.2) -> list[tuple[float, float]]:
    proc = _run(["ffmpeg", "-hide_banner", "-i", str(path), "-vn",
                 "-af", f"silencedetect=noise={threshold_db}dB:d={min_gap}", "-f", "null", "-"])
    starts = [float(v) for v in re.findall(r"silence_start: ([\d.]+)", proc.stderr)]
    ends = [float(v) for v in re.findall(r"silence_end: ([\d.]+)", proc.stderr)]
    return list(zip(starts, ends))


def check_audio_levels(path: Path, report: Report) -> None:
    loud = measure_loudness(path)
    if loud:
        report.facts.update(loud)
        lufs, peak = loud["lufs"], loud["true_peak_db"]
        if -17.0 <= lufs <= -13.0:
            report.add(PASS, "audio.loudness", f"Loudness {lufs:.1f} LUFS — in the healthy Shorts range.")
        elif lufs < -20.0:
            report.add(FAIL, "audio.too_quiet",
                       f"Loudness {lufs:.1f} LUFS — voice will sound buried next to other Shorts.",
                       "Normalise toward -16 LUFS: shorts-doctor fix-audio in.wav out.wav")
        else:
            report.add(WARN, "audio.loudness",
                       f"Loudness {lufs:.1f} LUFS — aim for roughly -16 to -14 LUFS.")
        if peak > -0.5:
            report.add(WARN, "audio.true_peak",
                       f"True peak {peak:.1f} dBTP — platform re-encoding may clip. Keep ≤ -1 dBTP.")
        else:
            report.add(PASS, "audio.true_peak", f"True peak {peak:.1f} dBTP.")

    gaps = [(s, e) for s, e in measure_silence(path) if e - s > 2.5]
    for start, end in gaps:
        report.add(WARN, "audio.silence_gap",
                   f"{end - start:.1f}s of near-silence starting at {start:.1f}s — viewers swipe here.")


def check_voice_stem(path: Path, report: Report,
                     media_duration: float | None = None) -> None:
    """Verify the narration stem on its own, before music can hide problems.

    A final mix can measure fine while the voice inside it is stretched or
    buried — that is exactly the bug this project was born from. Checking
    the stem separately (rate, duration, loudness) catches it pre-mix.
    """
    probe = probe_media(path)
    audio = next((s for s in probe.get("streams", [])
                  if s.get("codec_type") == "audio"), None)
    if not audio:
        report.add(FAIL, "voice.no_audio", f"Voice stem {path.name} has no audio stream.")
        return
    rate = int(audio.get("sample_rate", 0))
    report.facts["voice_sample_rate"] = rate
    if rate == 192000:
        report.add(FAIL, "voice.sample_rate_192k",
                   "Voice stem is 192 kHz — loudnorm output that was never resampled back.",
                   "Resample before mixing: shorts-doctor fix-audio voice.wav voice-fixed.wav")
    elif rate not in (44100, 48000):
        report.add(WARN, "voice.sample_rate",
                   f"Voice stem sample rate is {rate} Hz — prefer 44100 or 48000.")
    else:
        report.add(PASS, "voice.sample_rate", f"Voice stem sample rate {rate} Hz.")

    stem_duration = float(probe["format"]["duration"]) if probe.get("format", {}).get("duration") else None
    if stem_duration:
        report.facts["voice_duration_s"] = round(stem_duration, 2)
    if stem_duration and media_duration and abs(stem_duration - media_duration) > 2.0:
        report.add(WARN, "voice.duration_mismatch",
                   f"Voice stem is {stem_duration:.1f}s but the video is {media_duration:.1f}s — "
                   "a stretched or truncated narration hides here.")

    loud = measure_loudness(path)
    if loud:
        report.facts["voice_lufs"] = loud["lufs"]
        if loud["lufs"] < -23.0:
            report.add(FAIL, "voice.too_quiet",
                       f"Voice stem loudness {loud['lufs']:.1f} LUFS — narration will be buried under music.",
                       "Normalise the stem toward -16 LUFS before mixing.")
        elif loud["lufs"] < -19.0:
            report.add(WARN, "voice.quiet",
                       f"Voice stem loudness {loud['lufs']:.1f} LUFS — quiet; duck music hard or normalise.")
        else:
            report.add(PASS, "voice.loudness",
                       f"Voice stem loudness {loud['lufs']:.1f} LUFS — audible on its own.")


def fix_audio(src: Path, dst: Path, target_lufs: float = -16.0) -> dict:
    """Normalise loudness the safe way: loudnorm, then resample back to 44.1 kHz.

    The resample step is the whole point — without it loudnorm's 192 kHz
    output can silently stretch/bury a voice track in later pipeline stages.
    """
    if dst.exists():
        raise FileExistsError(f"{dst} already exists — refusing to overwrite.")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found — install FFmpeg first.")
    proc = _run(["ffmpeg", "-hide_banner", "-y", "-i", str(src),
                 "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11,aresample=44100",
                 "-ar", "44100", str(dst)])
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-300:]}")
    probe = probe_media(dst)
    audio = next(s for s in probe["streams"] if s.get("codec_type") == "audio")
    rate = int(audio["sample_rate"])
    if rate != 44100:
        raise RuntimeError(f"output sample rate is {rate}, expected 44100")
    return {"output": str(dst), "sample_rate": rate, **measure_loudness(dst)}
