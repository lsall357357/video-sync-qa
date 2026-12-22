import contextlib
import io
import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/video-sync-qa/scripts"))
import audit
import sound

HZ = 8000


def movie(path, pcm, edit=(), delay=0):
    with av.open(str(path), "w", format="matroska") as dest:
        v = dest.add_stream("ffv1", rate=20)
        v.codec_context.width = 192
        v.codec_context.height = 108
        v.codec_context.pix_fmt = "yuv420p"
        if pcm is not None:
            a = dest.add_stream("pcm_s16le", rate=HZ)
            a.codec_context.layout = "mono"
        for i in range(90):
            image = np.full((108, 192, 3), 55 + i % 10, dtype="uint8")
            if 24 <= i < 36:
                image[:54, :96] = 200
            if i in edit:
                image[-40:, -48:] = [80, 190, 110]
            f = av.VideoFrame.from_ndarray(image, format="rgb24")
            f.pts = i
            for packet in v.encode(f):
                dest.mux(packet)
            if pcm is not None:
                samples = pcm[i * 400 : i * 400 + 400]
                frame = av.AudioFrame.from_ndarray(samples[None, :], format="s16", layout="mono")
                frame.sample_rate = HZ
                frame.pts = i * 400 + delay
                for packet in a.encode(frame):
                    dest.mux(packet)
        for packet in v.encode():
            dest.mux(packet)
        if pcm is not None:
            for packet in a.encode():
                dest.mux(packet)


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.root = Path(cls.dir.name)
        cls.video = cls.root / "good.mkv"
        cls.ref = cls.root / "reference.wav"
        cls.data = np.random.default_rng(12).integers(-10000, 10000, HZ * 9 // 2, dtype="int16")
        cls.data[-2000:] = 0
        with wave.open(str(cls.ref), "wb") as w:
            w.setparams((1, 2, HZ, 0, "NONE", ""))
            w.writeframes(cls.data.tobytes())
        movie(cls.video, cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def check(self, *opts, video=None, ref=True):
        out = self.root / self._testMethodName
        args = ["audit", str(video or self.video), "--out", str(out)]
        if ref:
            args += ["--reference", str(self.ref)]
        with contextlib.redirect_stdout(io.StringIO()):
            code = audit.main(args + list(map(str, opts)))
        self.r = json.loads((out / "report.json").read_text())
        self.codes = [x["code"] for x in self.r["issues"]]
        self.assertTrue((out / "index.html").is_file())
        self.assertEqual(
            code, {"PASS": 0, "REVIEW": 1, "FAIL": 1, "INCOMPLETE": 2}[self.r["status"]]
        )
        return self.r["status"]

    def test_good_cut(self):
        self.assertEqual(
            self.check("--fps", 20, "--frames", 90, "--size", "192x108", "--duration", 4.5),
            "PASS",
            self.codes,
        )
        self.assertTrue(all(a["residual_ms"] == 0 for a in self.r["alignment"]))

    def test_shift_by_samples(self):
        p = self.root / "late.mkv"
        movie(p, np.roll(self.data, 960))
        self.assertEqual(self.check(video=p), "FAIL")
        self.assertIn("voice_offset", self.codes)
        self.assertEqual(self.r["alignment"][0]["residual_ms"], 120)

    def test_stream_pts_delay(self):
        p = self.root / "pts.mkv"
        movie(p, self.data, delay=800)
        self.assertEqual(self.check(video=p), "FAIL")
        self.assertEqual(self.r["alignment"][0]["residual_ms"], 100)

    def test_intentional_lead(self):
        p = self.root / "lead.mkv"
        movie(p, self.data, delay=800)
        self.assertEqual(self.check("--offset", 0.1, video=p), "PASS", self.codes)

    def test_progressive_shift(self):
        ref = np.random.default_rng(1).normal(0, 0.1, 12000 * 6)
        actual = np.zeros_like(ref)
        for i in range(6):
            start = i * 12000
            actual[start : start + 12000] = np.roll(ref[start : start + 12000], 160 * i)
        issues = []
        rows = sound.alignment(ref, actual, 0, 1, 0.06, lambda *a, **k: issues.append(a[1]))
        self.assertEqual(rows[-1]["residual_ms"], 100)
        self.assertIn("voice_drift", issues)

    def test_continuous_clock_drift(self):
        ref = np.random.default_rng(1).normal(size=HZ * 90)
        ref = np.convolve(ref, np.ones(5) / 5, "same")
        actual = np.interp(np.arange(len(ref)) / 1.001, np.arange(len(ref)), ref)
        problems = []
        rows = sound.alignment(ref, actual, 0, 2, 0.06, lambda *a, **k: problems.append(a[1]))
        self.assertIn("voice_drift", problems)
        self.assertAlmostEqual(rows[-1]["residual_ms"], 89.25, delta=1)
        self.assertGreaterEqual(rows[-1]["short_anchors"], 2)

    def test_unrelated_tracks(self):
        unrelated = np.random.default_rng(3).normal(size=len(self.data))
        issues = []
        rows = sound.alignment(
            self.data, unrelated, 0, 2, 0.06, lambda *a, **k: issues.append(a[1])
        )
        self.assertFalse(any(r["reliable"] for r in rows))
        self.assertIn("no_reliable_audio_match", issues)

    def test_planned_visual_lead(self):
        plan = self.root / "planned.json"
        plan.write_text(
            json.dumps(
                [
                    dict(
                        id="intro",
                        cue=1.6,
                        appear=1.2,
                        reason="Read before speech",
                        roi=[0, 0, 0.45, 0.45],
                    )
                ]
            )
        )
        self.assertEqual(self.check("--events", plan), "PASS", self.codes)
        self.assertEqual(self.r["events"][0]["change_at"], 1.2)

    def test_valid_silent_cut(self):
        p = self.root / "no-sound.mkv"
        movie(p, None)
        self.assertEqual(self.check("--silent", video=p, ref=False), "PASS")

    def test_repeated_tones_not_trusted(self):
        tone = np.sin(np.arange(36000) * np.pi / 12)
        rows = sound.alignment(tone, tone, 0, 1, 0.06, lambda *a, **k: None)
        self.assertFalse(any(x["reliable"] for x in rows))

    def test_no_reference_no_sync_claim(self):
        self.assertEqual(self.check(ref=False), "REVIEW")

    def test_missing_track(self):
        p = self.root / "silent.mkv"
        movie(p, None)
        self.assertEqual(self.check(video=p), "FAIL")
        self.assertIn("missing_audio", self.codes)

    def test_lock_drift(self):
        script = self.root / "abc.txt"
        script.write_text("A")
        lock = self.root / "approved.json"
        audit.main(["lock", "--script", str(script), "--out", str(lock)])
        script.write_text("B")
        caps = self.root / "ab.srt"
        caps.write_text("1\n00:00:00,000 --> 00:00:01,000\nB\n")
        self.assertEqual(self.check("--lock", lock, "--script", script, "--captions", caps), "FAIL")
        self.assertIn("locked_input_changed_or_missing", self.codes)

    def test_caption_numbers_overlap_bounds(self):
        caps = self.root / "bad.srt"
        caps.write_text(
            "1\n00:00:00,000 --> 00:00:02,000\n2.5%\n\n2\n00:00:01,800 --> 00:00:05,000\nA"
        )
        script = self.root / "orig.txt"
        script.write_text("25%A")
        self.assertEqual(self.check("--script", script, "--captions", caps), "FAIL")
        for code in ("caption_text_differs", "caption_overlap", "caption_invalid"):
            self.assertIn(code, self.codes)

    def test_word_timing(self):
        caps = self.root / "timing.json"
        caps.write_text(json.dumps([[1.1, 1.7, "Hi!"]]))
        transcript = self.root / "words.json"
        transcript.write_text(
            json.dumps({"segments": [{"words": [{"word": "hi", "start": 0.1, "end": 0.7}]}]})
        )
        self.assertEqual(self.check("--words", transcript, "--captions", caps), "REVIEW")
        self.assertIn("caption_speech_offset", self.codes)

    def test_roi_and_hold(self):
        plan = self.root / "events.json"
        plan.write_text(
            json.dumps(
                [
                    dict(
                        id="<img src=x>",
                        cue=0.9,
                        roi=[0, 0, 0.45, 0.45],
                        readable=1.45,
                        exit=1.75,
                        min_hold=0.8,
                    )
                ]
            )
        )
        self.assertEqual(self.check("--events", plan), "FAIL")
        self.assertIn("short_reading_hold", self.codes)
        self.assertIn("roi_change_offset", self.codes)
        self.assertAlmostEqual(self.r["events"][0]["change_at"], 1.2)
        self.assertNotIn(
            "<img src=x>", (self.root / self._testMethodName / "index.html").read_text()
        )

    def test_one_frame_outside_edit(self):
        p = self.root / "edit.mkv"
        movie(p, self.data, {10, 11, 12, 49})
        self.assertEqual(
            self.check("--baseline", self.video, "--allow", "0.5:0.7", video=p), "REVIEW"
        )
        self.assertEqual(
            self.r["outside_edits"], [{"start": 2.45, "last_frame": 2.45, "frames": 1}]
        )
        self.assertTrue(any(s["comparison"] for s in self.r["stills"]))

    def test_picture_allowance_not_sound(self):
        p = self.root / "voice-edit.mkv"
        changed = self.data.copy()
        changed[4000:5000] = 0
        movie(p, changed, {11})
        self.check("--baseline", self.video, "--allow", "0.5:0.7", video=p)
        self.assertIn("audio_changed_outside_edit", self.codes)
        self.assertEqual(self.r["outside_edits"], [])

    def test_broken_file_incomplete(self):
        p = self.root / "broken.mp4"
        p.write_bytes(b"broken")
        self.assertEqual(self.check(video=p), "INCOMPLETE")

    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            audit.main(["audit", str(self.video), "--out", str(self.root)])


if __name__ == "__main__":
    unittest.main()
