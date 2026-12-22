import contextlib
import io
import json
import os
import shutil
import subprocess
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


def movie(path, pcm, edit=(), delay=0, indices=range(90), tiny=None):
    with av.open(str(path), "w", format="matroska") as dest:
        v = dest.add_stream("ffv1", rate=20)
        v.codec_context.width = 192
        v.codec_context.height = 108
        v.codec_context.pix_fmt = "yuv420p"
        if pcm is not None:
            a = dest.add_stream("pcm_s16le", rate=HZ)
            a.codec_context.layout = "mono"
        for i, source in enumerate(indices):
            image = np.full((108, 192, 3), 55 + source % 10, dtype="uint8")
            if 24 <= source < 36:
                image[:54, :96] = 200
            if i == tiny:
                image[32:37, 26:30] = 238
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

    def linked(self):
        folder = self.root / (self._testMethodName + "-sources")
        folder.mkdir()
        audio = folder / "speech.wav"
        shutil.copyfile(self.ref, audio)
        doc = {
            "schema": "narration-timeline/v1",
            "media": {"speech.wav": audit.sha(audio)},
            "duration": 4.5,
            "complete": True,
            "cues": [
                dict(id="a", text="21万", start=0, end=1, timing="asr"),
                dict(id="b", text="结束", start=1, end=2, timing="asr"),
            ],
        }
        self.side = folder / "speech.timeline.json"
        self.side.write_text(json.dumps(doc))
        return folder, audio, doc

    def test_timeline_automatically_finds_text_and_times(self):
        folder, ref, doc = self.linked()
        video = folder / "film.mkv"
        shutil.copyfile(self.video, video)
        sub = folder / "film.srt"
        sub.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\n12万\n\n2\n00:00:01,000 --> 00:00:02,000\n结束\n",
            encoding="utf-8",
        )
        self.assertEqual(self.check("--reference", ref, ref=False, video=video), "FAIL")
        bad = self.r["issues"][0]
        self.assertEqual((bad["index"], bad["expected"], bad["actual"]), (1, "21", "12"))
        self.assertTrue((self.root / self._testMethodName / bad["frame"]).is_file())
        self.assertEqual(self.r["captions"]["speech_deltas"], [[2, 0, 0]])
        self.assertIn("timeline_text", self.r["checks"])
        self.assertIn("voice_windows", self.r["checks"])

    def test_recheck_missing_extra_repeated_and_numeric(self):
        folder, ref, doc = self.linked()
        script = folder / "body.txt"
        script.write_text("21万。原文。21万。结尾。", encoding="utf-8")
        captions = folder / "bad.json"
        captions.write_text(
            json.dumps([[0, 1, "12万"], [1, 2, "原稿"], [2, 3, "12万"], [3, 4, "结尾"]])
        )
        self.check("--script", script, "--captions", captions)
        self.assertEqual([i["index"] for i in self.r["issues"]], [1, 2, 3])
        previous = self.root / self._testMethodName / "report.json"
        out = folder / "second"
        captions.write_text(
            json.dumps([[0, 1, "21万"], [1, 2, "原文"], [2, 3, "21万"], [3, 4, "结尾"]])
        )
        argv = [
            "audit",
            self.video,
            "--reference",
            self.ref,
            "--script",
            script,
            "--captions",
            captions,
            "--out",
            out,
            "--previous",
            previous,
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audit.main(list(map(str, argv))), 0)
        check = json.loads((out / "report.json").read_text())["recheck"]
        self.assertTrue(check["comparable"])
        self.assertEqual(len(check["no_longer_seen"]), 3)
        self.assertEqual(check["changed_inputs"], ["captions"])

    def test_missing_and_extra_text_can_be_localized(self):
        folder, _, _ = self.linked()
        script = folder / "expected.txt"
        script.write_text("AlphaStart middle End", encoding="utf-8")
        captions = folder / "captions.json"
        captions.write_text(json.dumps([[0, 1, "Alpha"], [1, 2, "middle"], [2, 3, "End extra"]]))
        self.check("--script", script, "--captions", captions)
        self.assertEqual([i["location"] for i in self.r["issues"]], ["nearest", "cue"])
        self.assertTrue(all(i["frame"] for i in self.r["issues"]))

    def test_stale_timeline_cannot_certify(self):
        folder, ref, doc = self.linked()
        doc["media"]["speech.wav"] = "f" * 64
        self.side.write_text(json.dumps(doc))
        self.assertEqual(self.check("--reference", ref, ref=False), "REVIEW")
        self.assertIn("ignored_timeline", self.codes)
        self.assertNotIn("timeline", self.r["checks"])
        self.assertIn("voice_windows", self.r["checks"])

    def test_path_escape_and_symlinks(self):
        folder, ref, doc = self.linked()
        doc["media"] = {"../reference.wav": audit.sha(ref), "linked.wav": audit.sha(ref)}
        try:
            (folder / "linked.wav").symlink_to(ref)
        except OSError:
            pass
        self.side.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "No unique"):
            self.check("--timeline", self.side, ref=False)

    def test_estimated_cues_not_treated_as_measured(self):
        folder, ref, doc = self.linked()
        for cue in doc["cues"]:
            cue["timing"] = "estimated"
        self.side.write_text(json.dumps(doc))
        caps = folder / "c.json"
        caps.write_text(json.dumps([[1, 2, "21万"], [2, 3, "结束"]]))
        events = folder / "events.json"
        events.write_text(json.dumps([dict(id="x", cue_id="b", first_visible=1.0)]))
        self.check("--timeline", self.side, "--events", events, "--captions", caps, ref=False)
        self.assertEqual(self.codes, ["estimated_visual_anchor"])
        self.assertEqual(self.r["captions"]["speech_deltas"], [])
        self.assertNotIn("timeline_times", self.r["checks"])

    def test_generated_srt_is_not_a_second_measurement(self):
        folder, ref, doc = self.linked()
        caps = folder / "c.json"
        caps.write_text(json.dumps([[0, 1, "21万"], [1, 2, "结束"]]))
        doc["draft_srt_sha256"] = audit.sha(caps)
        self.side.write_text(json.dumps(doc))
        self.check("--timeline", self.side, "--captions", caps, ref=False)
        self.assertIn("generated_caption_draft", self.codes)
        self.assertEqual(self.r["captions"]["speech_deltas"], [])

    def test_rounding_and_batching(self):
        folder, _, _ = self.linked()
        video = folder / "many.mkv"
        movie(video, None, indices=range(120))
        path = folder / "events.json"
        path.write_text(json.dumps([dict(id="tail", cue=4, first_visible=4, exit=6.0004)]))
        opts = [x for i in range(115) for x in ("--at", i / 20)]
        self.assertEqual(
            self.check("--silent", "--events", path, *opts, video=video, ref=False), "PASS"
        )
        self.assertGreater(len(self.r["stills"]), 110)
        self.assertEqual(self.r["still_batches"], 2)
        self.assertTrue(
            all((self.root / self._testMethodName / f["file"]).is_file() for f in self.r["stills"])
        )

    def test_tiny_frame_change(self):
        folder, _, _ = self.linked()
        video = folder / "glyph.mkv"
        movie(video, self.data, tiny=23)
        self.assertEqual(self.check("--baseline", self.video, video=video), "REVIEW")
        self.assertEqual(self.r["outside_edits"][0]["start"], 1.15)

    def test_retimed_baseline_does_not_hide_a_later_change(self):
        folder, ref, doc = self.linked()
        samples = np.concatenate((self.data[:8000], self.data[12000:]))
        with wave.open(str(ref), "wb") as w:
            w.setparams((1, 2, HZ, 0, "NONE", ""))
            w.writeframes(samples.tobytes())
        doc.update(
            media={ref.name: audit.sha(ref)},
            duration=4,
            edit=dict(
                parent_sha256=audit.sha(self.ref),
                start=0.5,
                old_end=1.5,
                new_end=1,
                shift_seconds=-0.5,
            ),
        )
        self.side.write_text(json.dumps(doc))
        video = folder / "short.mkv"
        movie(video, samples, edit={61}, indices=[*range(20), *range(30, 90)])
        opts = [
            "--baseline",
            self.video,
            "--reference",
            ref,
            "--baseline-reference",
            self.ref,
            "--allow",
            "0.5:1",
            "--allow-audio",
            "0.5:1",
        ]
        self.assertEqual(self.check(*opts, video=video, ref=False), "REVIEW", self.codes)
        self.assertTrue(self.r["comparison_complete"])
        self.assertEqual(self.r["outside_audio"], [])
        self.assertEqual(self.r["outside_edits"], [dict(start=3.05, last_frame=3.05, frames=1)])

    def test_retime_requires_permission_for_both_tracks(self):
        folder, ref, doc = self.linked()
        doc["edit"] = dict(
            parent_sha256=audit.sha(self.ref), start=0.5, old_end=1.5, new_end=1, shift_seconds=-0.5
        )
        self.side.write_text(json.dumps(doc))
        status = self.check(
            "--baseline",
            self.video,
            "--reference",
            ref,
            "--baseline-reference",
            self.ref,
            "--allow",
            "0.5:1",
            ref=False,
        )
        self.assertEqual(status, "INCOMPLETE")
        self.assertIn("allowances", self.r["issues"][0]["message"])

    def test_quiet_tail_is_not_a_false_anchor(self):
        data = np.zeros(HZ * 3)
        data[:12000] = np.random.default_rng(22).normal(0, 0.1, 12000)
        data[12000:12400] = 0.005
        track = data.copy()
        track[12000:] = np.random.default_rng(23).normal(0, 0.1, 12000)
        problems = []
        rows = sound.alignment(data, track, 0, 1, 0.06, lambda *a, **k: problems.append(a[1]))
        self.assertFalse(rows[-1]["reliable"])
        self.assertEqual(rows[-1]["coverage"], "quiet_tail")
        self.assertEqual(problems, [])
        data[12000:] = track[12000:]
        problems = []
        sound.alignment(data, np.roll(data, 960), 0, 1, 0.06, lambda *a, **k: problems.append(a[1]))
        self.assertIn("voice_offset", problems)

    @unittest.skipUnless(os.environ.get("NARRATION_STUDIO_CLI"), "Optional two-skill integration")
    def test_external_producer_and_automatic_discovery(self):
        folder = self.root / "handoff"
        folder.mkdir()
        text = folder / "text.txt"
        text.write_text("First. Second.", encoding="utf-8")
        data = folder / "asr.json"
        data.write_text(
            json.dumps(
                dict(
                    text="First. Second.",
                    segments=[
                        dict(
                            words=[
                                dict(word="First.", start=0.1, end=1.1),
                                dict(word="Second.", start=1.2, end=2.1),
                            ]
                        )
                    ],
                )
            )
        )
        bundle = folder / "bundle"
        result = subprocess.run(
            [
                sys.executable,
                os.environ["NARRATION_STUDIO_CLI"],
                "--home",
                folder,
                "--offline",
                "check",
                "--audio",
                self.ref,
                "--text",
                text,
                "--transcript",
                data,
                "--out",
                bundle,
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        ref = bundle / self.ref.name
        shutil.copyfile(self.ref, ref)
        cut = bundle / "delivery.mkv"
        shutil.copyfile(self.video, cut)
        cut.with_suffix(".vtt").write_text(
            "WEBVTT\n\n00:00.100 --> 00:01.100\nFirst.\n\n00:01.200 --> 00:02.100\nSecond.\n"
        )
        self.assertEqual(self.check("--reference", ref, ref=False, video=cut), "PASS", self.codes)
        self.assertEqual(self.r["timeline"]["measured"], 2)
        self.assertEqual(self.r["captions"]["speech_deltas"], [[1, 0, 0], [2, 0, 0]])
        self.assertIn("timeline_text", self.r["checks"])
        self.assertIn("timeline_times", self.r["checks"])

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
