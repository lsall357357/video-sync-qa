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

- Lock stores SHA-256 by role, without source paths. Supported roles are reference, captions, script, words, events, timeline, baseline and baseline-reference. Supply all locked roles again to audit. Edited or missing locked files fail. The report also checks that inputs stayed stable during the run.
- The first video stream is decoded in presentation order. Audio track `--track 0` is the default, indexed among audio streams. Multiple tracks merit review. Use `--fps` only when constant cadence is required. Variable frame rates are inspected by timestamps. Duration tolerance is one average frame. Set `--freeze` in seconds to tune the default 3 s near-static warning. Near-black runs of 200 ms or more and slow holds need context.
- Use `--reference` for the approved narration or mix. Matching compares 1.5 s windows of 8 kHz mono PCM against the delivery using normalized cross-correlation. The last partial block must be at least 200 ms. Silence contributes no evidence. The default search radius is ±2 s, adjustable with `--search` up to 30 s. Use `--offset` for a **known** nonnegative planned placement. Residual equals actual placement minus planned placement. A positive value means late. The default `--tolerance 0.06` flags a 60 ms limit on each confident window and on the difference between first and last reliable residuals. Use the project's actual tolerance where specified.
- Peaks below 0.55 or separated by less than 0.04 from a competing peak outside ±25 ms are uncertain. For weak but distinct broad peaks, a secondary check requires at least two independent 160 ms anchors with correlation ≥0.70, peak margin ≥0.12 and placements agreeing within 10 ms. The report uses their median offset and records the anchor count. Music, repeated sounds, strong time stretching or a replacement take can prevent a match. A low-energy tail followed by silence is recorded as quiet_tail when an overlapping window independently confirms the previous speech. It does not count as a new reliable anchor. Review other low-confidence windows. Voice matching alone does not test lip sync. `--packet-copy` additionally compares SHA-256 of ordered compressed audio payloads. This is stricter than waveform matching and does not compare container metadata.
- With only a finished file there is no original timing reference. The tool still checks decoding and flags that missing comparison. `--silent` expects no audible signal, not a missing reference for a voiced cut.

## Captions and visual cues

```sh
python3 "$QA" audit cut.mp4 --reference voice.wav --out review-02 \
  --captions captions.srt --script approved-spoken.txt --words measured.json \
  --events cues.json --at 8.3 --at 9.75
```

`--captions` accepts UTF-8 SRT, basic WebVTT, or JSON rows as `[start,end,text]` or `{"start":0,"end":1,"text":"Hello"}`. Use only the approved spoken body for `--script`. Normalization ignores whitespace, case and most punctuation, keeping numbers and common financial signs. Compare deliberately rewritten captions against their approved display text. The checker does not extract embedded captions or perform OCR.

`--words` accepts independent timed rows or Whisper JSON with `segments[].words[]`. Use timestamps measured on the final output, or explicitly rebase approved source times including intros before use. Exact matching spans with known boundaries remain comparable even when another line differs. Numeric changes, substitutions and additions include a cue index, time range and linked frame when available. Missing words use the nearest cue. Mismatches and offsets over `--caption-tolerance 0.25` require review. Do not reuse the same captions as independent speech evidence.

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
- The specified reading hold equals exit minus readable. It is tested against min_hold only if provided. Timing fields are declared evidence, not inferred text recognition. Review stills around the change and the spoken phrase. Evidence at the same decoded frame is combined. Stills are written in batches of 80, including full-resolution subtitle discrepancies and the start of each unexpected edit. Allow disk space for long films.

## Local revisions

```sh
python3 "$QA" audit revised.mp4 --reference master.wav --baseline approved.mp4 \
  --allow 4.0:5.2 --allow 27:29 --out review-03
```

Ranges are half-open, repeatable and independent for picture and audio. Audio changes require `--allow-audio START:END`. A reference still checks the full approved audio even inside an allowed edit, so supply the new approved track when changing sound. For comparison without a new reference, read the baseline results separately from the missing sync reference warning.

By default the cuts must share timing, rotation and dimensions. Pairing stops on a timeline mismatch above 2 ms. The tool scans every paired frame at 192×108 for mean RGB differences over 0.9 or more than 0.15% of pixels with channel differences above 25. A localized high-contrast thumbnail change also triggers a native-resolution luma patch check. Review pairs show the baseline at left. Re-encoding may produce false positives and tiny changes can escape detection. Audio is compared in 100 ms mono windows with an RMS difference threshold of 0.001 outside allowed ranges. For bit-level integrity use file hashes or audio packet checks.

## Results

Open `index.html` alongside the stills and `report.json`. These are private, self-contained local files. JSON contains input hashes, comparison scope, measurements, thresholds and issue codes. Exit 0 means PASS for executed checks, 1 means FAIL or REVIEW, and 2 means the operation did not complete. Review an incomplete report if present. Never overwrite a report or promote missing checks to passes.

## Timeline handoff

```sh
python3 "$QA" audit cut.mp4 --reference take/voice-1x.wav --out review-04
python3 "$QA" audit cut.mp4 --reference narration.wav --timeline checked/narration.timeline.json --captions actual.srt --out review-05
python3 "$QA" audit fixed.mp4 --reference narration.wav --timeline checked/narration.timeline.json --captions fixed.srt --previous review-05/report.json --out review-06
```

- Discovery checks the reference stem, or the video stem when no reference is given, plus `.timeline.json`. An explicit `--timeline` selects a different file. Without an explicit reference, only matching regular audio files named by basename in that folder qualify. A WAV takes precedence over its same-stem preview. Ambiguous or stale automatic companions are flagged. Invalid explicit inputs stop the operation. Use `--no-timeline` for an independent run without automatic discovery.
- An accepted timeline enables lookup of one same-stem SRT or WebVTT beside the video. Explicit captions, script and independent word times take precedence. Generated SRT drafts are excluded from automatic discovery. Caption comparisons concern the supplied sidecar. Inspect the encoded frames for hard subtitles.
- Compatible JSON has `schema` equal to `narration-timeline/v1`, `complete` true, a `media` map from audio basenames to SHA-256, decoded `duration` and ordered, nonoverlapping `cues`. Each cue has unique string `id`, display `text`, `start`, `end` and `timing`. Times are half-open seconds from audio start, rebased by `--offset`. Only `asr` and `verified` boundaries inform timing comparisons. `estimated` cues supply planning and text only. Optional `draft_srt_sha256` identifies a generated draft. A matching audio fingerprint binds the file, it does not establish the correctness of its script.
- Visual events can use `"cue_id":"c0002"` instead of a numeric cue. The speech anchor follows the bound recording. Declare `appear` and other visual times in cut time. Estimated anchors merit review.
- To compare cuts with one whole-cue pickup, provide `--baseline old.mp4 --baseline-reference old.wav --reference new.wav` and explicit `--allow` and `--allow-audio` ranges covering the replacement in the new cut. The new sheet's `edit` supplies `parent_sha256`, `start`, `old_end`, `new_end` and `shift_seconds`. The parent hash must match. Both deliveries are checked against their own sound. Constant-rate frames and PCM after the edit are compared with the corresponding old positions. Inspect both joins. For multiple cuts, changed intros or ambiguous rounding, use separately matched segments.
- `--previous` compares a fresh audit against a prior JSON report. Check `comparable`, `changed_inputs` and the repeated, new and no-longer-seen issue locations. A moved issue can change its key. The new verdict always comes from the new audit.
