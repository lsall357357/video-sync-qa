---
name: video-sync-qa
description: Inspect exported videos locally for audio/video sync, narration offset and drift, subtitle text and timing, visual cue and reading windows, render defects and unintended changes between cuts. Use for 成片验收、审片、音画同步、旁白漂移、字幕错字定位、局部返修对比、改后复验. Works across editors and renderers. For video creation or dubbing use the production skill instead.
---

# Video Sync QA

Work in the user's language. Review the actual export in the requested scope. Leave source media and approved versions intact. A review request does not authorize editing, rendering a replacement, uploading media or publishing.

1. Identify the delivery, approved spoken text, audio master, subtitle sidecar, cue notes, expected export settings and any previous cut. Use available inputs, never infer an intentional lead from the measured error. Preserve explicit exceptions. For a code-only change without a new render, say which source checks were possible and do not attribute them to an older export.
2. Use the absolute path to this skill's `scripts/video_qa.py`. Start with `python3 "$QA" doctor`. If needed and installation is in scope, `python3 "$QA" setup` prepares pinned Python wheels in a private environment. Respect offline constraints. Analysis is local. No model is required.
3. Choose the checks below. Use a **new** local report folder, outside the skill. See [CLI and evidence formats](references/checks.md) for exact arguments, time origins, thresholds and interpretation.
4. Inspect the findings and actual image files in the report. Prioritize out-of-scope edits, voice shifts, missing words, transitions, crowded text and time left after appearing. Look just before, during and after the issue. When available, play the affected section with sound. Check whether the spoken object is identifiable at the intended phrase, whether the viewer can finish reading, and whether subtitles cover details. A region change alone cannot establish identity, semantics, occlusion or readability.
5. Lead with the verdict and highest-impact findings. Give the timecode, expected vs observed behavior, evidence and a specific correction. Inspect reports yourself. Give the user actionable times and corrections, checks actually run and material gaps. Link evidence when useful. Distinguish machine checks from continuous playback, listening, device review and user approval. Do not silently change tolerances to force a pass.

## Select evidence

- Technical delivery only or no source available — `audit cut.mp4 --out review`. With no reference, describe sync as unverified. For intentionally silent work add `--silent`.
- Voice-led video — add `--reference narration.wav`. For a planned intro use `--offset 1.5` only when supported by the timeline. The reference should be the approved edit at its intended speed. Use `--packet-copy` for required encoded stream reuse.
- Subtitles — add `--captions captions.srt --script spoken.txt`. Use `--words measured.json` for independent speech evidence in **cut time**. A script match only checks the supplied text. Check burned-in captions in the actual images.
- Visual cues — add `--events cues.json` for known times and regions. Otherwise select review moments with repeated `--at SECONDS`. Keep planned display time and speech time distinct. Readability starts after the reveal completes.
- Revision — add `--baseline approved.mp4 --allow 12:15`. Picture and audio permissions are separate. Add `--allow-audio 12:15` only for intended sound changes. Inspect boundary pairs and unexplained differences. For a single retimed pickup with verified parent audio see the retimed comparison in the reference. Otherwise compare matched segments separately.
- If producing a film and asked to preserve inputs, run `lock` against approved sources before work. Verify that same manifest with `--lock`. Never reconstruct historical approval from today's files.

Use existing renderer checks for component geometry, layer collisions or project-specific acceptance. Use the production skill for a subsequent authorized fix. Exit 1 means read the findings. Exit 2 means incomplete, not a successful inspection.

## Automatic handoff and recheck

- Use the current audio master from the production task. Its matching timeline is discovered automatically. For a newer timeline in another folder supply `--timeline` alongside `--reference`. Use actual approved captions or the delivery sidecar. Explicit script and independent speech times take priority. A draft SRT or estimated timing cannot verify an export by itself.
- Inspect each subtitle discrepancy at its cue number, time range and linked frame. Check adjacent lines for missing or repeated wording. Compare burned-in text directly in the delivered frames. Use a measured `cue_id` in a visual event when available. Keep planned reveal timing separate.
- For an authorized repair, have the production workflow correct only the affected source, refresh dependent timings and render a new cut. Rerun the same checks in a fresh folder with `--previous old/report.json`. Confirm no checks were dropped, verify changed inputs and inspect new or persistent findings. Never waive an edit interval based on a timeline alone.
