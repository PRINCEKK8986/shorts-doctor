import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from shorts_doctor.core import (  # noqa: E402
    FAIL, PASS, WARN, Report, check_captions, check_probe, check_script,
    parse_captions,
)

SRT = """1
00:00:00,200 --> 00:00:02,200
240 km/h se 0, sirf 2 second?

2
00:00:02,400 --> 00:00:04,900
Ye carrier ka arrestor wire hai.
"""

VTT = """WEBVTT

00:00.500 --> 00:02.500
Pehli line

00:02.700 --> 00:05.000
Doosri line
"""


class CaptionTests(unittest.TestCase):
    def test_parse_srt(self):
        caps = parse_captions(SRT)
        self.assertEqual(len(caps), 2)
        self.assertAlmostEqual(caps[0].start, 0.2)
        self.assertAlmostEqual(caps[1].end, 4.9)

    def test_parse_vtt(self):
        caps = parse_captions(VTT)
        self.assertEqual(len(caps), 2)
        self.assertAlmostEqual(caps[0].start, 0.5)

    def test_good_captions_pass(self):
        report = Report("x.srt")
        check_captions(parse_captions(SRT), report, media_duration=44)
        self.assertNotIn(FAIL, [i.severity for i in report.issues])

    def test_overlap_and_fast_caption_fail(self):
        bad = parse_captions(
            "1\n00:00:03,000 --> 00:00:04,000\n"
            "This caption is far too long to read in one single second honestly\n\n"
            "2\n00:00:03,500 --> 00:00:05,000\nOverlap\n")
        report = Report("bad.srt")
        check_captions(bad, report)
        codes = {i.code for i in report.issues if i.severity == FAIL}
        self.assertIn("captions.overlap", codes)
        self.assertIn("captions.too_fast", codes)
        self.assertEqual(report.exit_code(), 2)


class ScriptTests(unittest.TestCase):
    def test_number_hook_passes(self):
        report = Report("s.txt")
        check_script("240 km/h se 0 sirf 2 second mein? " + "word " * 90, report)
        self.assertIn(PASS, [i.severity for i in report.issues])

    def test_missing_hook_warns_and_strict_fails(self):
        report = Report("s.txt")
        check_script("Aaj hum ek interesting cheez dekhenge. " + "word " * 90, report)
        self.assertEqual(report.worst, WARN)
        self.assertEqual(report.exit_code(), 0)
        self.assertEqual(report.exit_code(strict=True), 1)


class ProbeTests(unittest.TestCase):
    def _probe(self, rate=44100, w=720, h=1280):
        return {
            "format": {"duration": "44.0"},
            "streams": [
                {"codec_type": "video", "width": w, "height": h},
                {"codec_type": "audio", "sample_rate": str(rate)},
            ],
        }

    def test_healthy_probe(self):
        report = Report("v.mp4")
        check_probe(self._probe(), report)
        self.assertEqual(report.worst, PASS)

    def test_loudnorm_192k_trap_fails(self):
        report = Report("v.mp4")
        check_probe(self._probe(rate=192000), report)
        fail_codes = {i.code for i in report.issues if i.severity == FAIL}
        self.assertIn("audio.sample_rate_192k", fail_codes)

    def test_landscape_fails(self):
        report = Report("v.mp4")
        check_probe(self._probe(w=1280, h=720), report)
        self.assertEqual(report.worst, FAIL)


if __name__ == "__main__":
    unittest.main()
