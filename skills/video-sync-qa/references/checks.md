# Commands and evidence formats

Use local files only. Times are seconds from the beginning of playback, including any intro. Picture dimensions and regions refer to the coded frame before display rotation. Inputs may contain private data, keep the entire report directory local.

## Setup

Set `QA` to the absolute path of `scripts/video_qa.py`. Use Python 3.9+ as launcher, with uv available or Python 3.12–3.14 with venv and pip. Binary wheels must be available for the host. Setup can download Python 3.12 via uv. If the current interpreter already has the pinned dependencies, it is reused. The managed runtime lives at `~/.local/share/video-sync-qa/venv`. Override the parent with `VIDEO_QA_HOME`. No system FFmpeg executable, speech model, network service or API key is required to audit a file.

```sh
python3 "$QA" doctor
python3 "$QA" setup
python3 "$QA" audit --help
```

## Whole cut

```sh
python3 "$QA" lock --script script.txt --reference master.wav --captions en.srt --out approved.json
python3 "$QA" audit cut.mp4 --out review-01 --lock approved.json \
  --reference master.wav --captions en.srt --script script.txt \
  --size 1920x1080 --fps 30 --frames 2700 --duration 90
```

- Lock stores SHA-256 by role, without source paths. Supported roles are reference, captions, script, words, events and baseline. Supply all locked roles again to audit. Edited or missing locked files fail. The report also checks that inputs stayed stable during the run.
- The first video stream is decoded in presentation order. Audio track `--track 0` is the default, indexed among audio streams. Multiple tracks merit review. Use `--fps` only when constant cadence is required. Variable frame rates are inspected by timestamps. Duration tolerance is one average frame. Set `--freeze` in seconds to tune the default 3 s near-static warning. Near-black runs of 200 ms or more and slow holds need context.
- Use `--reference` for the approved narration or mix. Matching compares 1.5 s windows of 8 kHz mono PCM against the delivery using normalized cross-correlation. The last partial block must be at least 200 ms. Silence contributes no evidence. The default search radius is ±2 s, adjustable with `--search` up to 30 s. Use `--offset` for a **known** nonnegative planned placement. Residual equals actual placement minus planned placement. A positive value means late. The default `--tolerance 0.06` flags a 60 ms limit on each confident window and on the difference between first and last reliable residuals. Use the project's actual tolerance where specified.
- Peaks below 0.55 or separated by less than 0.04 from a competing peak outside ±25 ms are uncertain. For weak but distinct broad peaks, a secondary check requires at least two independent 160 ms anchors with correlation ≥0.70, peak margin ≥0.12 and placements agreeing within 10 ms. The report uses their median offset and records the anchor count. Music, repeated sounds, strong time stretching or a replacement take can prevent a match. Review low-confidence windows. Voice matching alone does not test lip sync. `--packet-copy` additionally compares SHA-256 of ordered compressed audio payloads. This is stricter than waveform matching and does not compare container metadata.
- With only a finished file there is no original timing reference. The tool still checks decoding and flags that missing comparison. `--silent` expects no audible signal, not a missing reference for a voiced cut.

## Captions and visual cues

```sh
python3 "$QA" audit cut.mp4 --reference voice.wav --out review-02 \
  --captions captions.srt --script approved-spoken.txt --words measured.json \
  --events cues.json --at 8.3 --at 9.75
```

`--captions` accepts UTF-8 SRT, basic WebVTT, or JSON rows as `[start,end,text]` or `{"start":0,"end":1,"text":"Hello"}`. Use only the approved spoken body for `--script`. Normalization ignores whitespace, case and most punctuation, keeping numbers and common financial signs. Compare deliberately rewritten captions against their approved display text. The checker does not extract embedded captions or perform OCR.

`--words` accepts independent timed rows or Whisper JSON with `segments[].words[]`. Use timestamps measured on the final output, or explicitly rebase approved source times including intros before use. Exact normalized text and known boundaries are required for a timing comparison. Mismatches and offsets over `--caption-tolerance 0.25` require review. Do not reuse the same captions as independent speech evidence.

Example event list for `--events`:

```json
[
  {
    "id": "total",
    "cue": 9.8,
    "appear": 9.4,
    "reason": "Show the total before the presenter reads it",
    "roi": [0.45, 0.25, 0.25, 0.12],
    "readable": 9.7,
    "emphasis": 9.8,
    "exit": 12.1,
    "min_hold": 1.6
  }
]
```

- Give each event a unique id and spoken `cue`. `appear` defaults to cue. Explain intentional offsets beyond `--visual-tolerance 0.15`. A supplied `first_visible` is an external observation. Older arrays with `expected` and `first_visible` also work. Preserve the original speech time separately when reconstructing a planned preview.
- For a clean, stable background use a tight normalized `roi` of [left, top, width, height]. The first sampled frame in the interval is the reference. Default `pre` is 0.6 s before appear, `post` is 0.8 s after. The first mean absolute RGB change of at least `threshold` (default 8 on a 0–255 scale) on the 192×108 analysis image is logged. A pan, unrelated motion or already-visible element can invalidate this measurement. Check full resolution when uncertain.
- The specified reading hold equals exit minus readable. It is tested against min_hold only if provided. Timing fields are declared evidence, not inferred text recognition. Review stills around the change and the spoken phrase. Up to 96 images are written. Use focused events for long films.

## Local revisions

```sh
python3 "$QA" audit revised.mp4 --reference master.wav --baseline approved.mp4 \
  --allow 4.0:5.2 --allow 27:29 --out review-03
```

Ranges are half-open, repeatable and independent for picture and audio. Audio changes require `--allow-audio START:END`. A reference still checks the full approved audio even inside an allowed edit, so supply the new approved track when changing sound. For comparison without a new reference, read the baseline results separately from the missing sync reference warning.

The cuts must share timing, rotation and dimensions. Pairing stops on a timeline mismatch above 2 ms. The tool scans every paired frame at 192×108 for mean RGB differences over 0.9 or more than 0.15% of pixels with channel differences above 25. Review pairs show the baseline at left. Re-encoding may produce false positives and tiny changes can escape detection. Audio is compared in 100 ms mono windows with an RMS difference threshold of 0.001 outside allowed ranges. For bit-level integrity use file hashes or audio packet checks.

## Results

Open `index.html` alongside the stills and `report.json`. These are private, self-contained local files. JSON contains input hashes, comparison scope, measurements, thresholds and issue codes. Exit 0 means PASS for executed checks, 1 means FAIL or REVIEW, and 2 means the operation did not complete. Review an incomplete report if present. Never overwrite a report or promote missing checks to passes.
