"""CLI, locked inputs, coverage and evidence."""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import cues
import handoff

ROLES = (
    "reference",
    "script",
    "captions",
    "events",
    "words",
    "baseline",
    "timeline",
    "baseline_reference",
)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def interval(value):
    a, b = map(cues.number, value.split(":"))
    if a >= b:
        raise ValueError("Invalid edit interval")
    return a, b


def positive(value):
    x = float(value)
    if not math.isfinite(x) or x <= 0:
        raise ValueError("Expected a positive number")
    return x


def command():
    p = argparse.ArgumentParser(description="Video Sync QA")
    commands = p.add_subparsers(dest="action", required=True)
    lock = commands.add_parser("lock", help="Fingerprint approved inputs before editing")
    audit = commands.add_parser("audit", help="Inspect one delivery")
    for cmd in (lock, audit):
        for key in ROLES:
            cmd.add_argument("--" + key.replace("_", "-"), type=Path)
        cmd.add_argument("--out", required=True, type=Path)
    audit.add_argument("video", type=Path)
    audit.add_argument("--lock", type=Path)
    audit.add_argument("--previous", type=Path, help="Prior report.json for a fresh recheck")
    audit.add_argument("--no-timeline", action="store_true", help="Disable companion discovery")
    audit.add_argument(
        "--offset",
        type=cues.number,
        default=0,
        help="Planned reference start on cut timeline, seconds",
    )
    audit.add_argument("--search", type=positive, default=2.0)
    audit.add_argument("--tolerance", type=cues.number, default=0.06)
    audit.add_argument("--visual-tolerance", type=cues.number, default=0.15)
    audit.add_argument("--caption-tolerance", type=cues.number, default=0.25)
    audit.add_argument("--track", type=int, default=0)
    audit.add_argument("--silent", action="store_true", help="Intentionally silent video")
    audit.add_argument(
        "--packet-copy", action="store_true", help="Require identical encoded audio payload"
    )
    audit.add_argument(
        "--allow",
        type=interval,
        action="append",
        default=[],
        help="Allowed picture range start:end",
    )
    audit.add_argument(
        "--allow-audio",
        type=interval,
        action="append",
        default=[],
        help="Allowed sound range start:end",
    )
    audit.add_argument("--freeze", type=positive, default=3.0)
    audit.add_argument("--at", type=cues.number, action="append", default=[])
    audit.add_argument("--size", type=lambda s: list(map(int, s.lower().split("x"))))
    audit.add_argument("--fps", type=positive)
    audit.add_argument("--duration", type=positive)
    audit.add_argument("--frames", type=int)
    return p


def validate(args):
    if args.silent and (args.reference or args.packet_copy):
        raise ValueError("Silent mode conflicts with reference matching")
    if not args.reference and (args.offset or args.packet_copy):
        raise ValueError("Offset or packet checks require a reference")
    if args.packet_copy and args.offset:
        raise ValueError("Packet copy checks require zero planned offset")
    if args.track < 0 or args.search > 30 or args.search <= args.tolerance:
        raise ValueError(
            "Use a nonnegative track index and a search radius above tolerance, up to 30 seconds"
        )
    if not args.baseline and (args.allow or args.allow_audio):
        raise ValueError("Allowed intervals require a baseline")
    if (args.words or args.script) and not args.captions:
        raise ValueError("Provide external captions to compare against text or speech times")
    if args.words and args.words.resolve() == args.captions.resolve():
        raise ValueError("Speech evidence must be independent from captions")
    if args.size is not None and (len(args.size) != 2 or min(args.size) <= 0):
        raise ValueError("Use --size WIDTHxHEIGHT")
    if args.frames is not None and args.frames <= 0:
        raise ValueError("Use a positive frame count")


def fingerprints(args):
    return {name: sha(getattr(args, name)) for name in ROLES if getattr(args, name)}


def audio(args, report, issue):
    import sound

    samples, info = sound.decoded(args.video, args.track)
    report["audio"] = info
    if samples is None:
        if not args.silent:
            issue("FAIL", "missing_audio")
    else:
        if info["gaps"] or info["missing_pts"]:
            issue("REVIEW", "audio_timestamp_discontinuity")
        if info["tracks"] > 1:
            issue("REVIEW", "multiple_audio_tracks", selected=args.track)
        if args.silent:
            if info["peak"] > 0.0001:
                issue("FAIL", "expected_silence")
        elif info["peak"] < 0.0001:
            issue("FAIL", "silent_audio")
        if abs(info["end"] - report["video"]["end"]) > 0.1:
            issue(
                "REVIEW", "unequal_track_ends", delta=round(info["end"] - report["video"]["end"], 4)
            )
        if info["start"] > 0.10 and not args.offset:
            issue("REVIEW", "late_audio_stream", info["start"])
        if args.reference:
            ref, meta = sound.decoded(args.reference)
            if ref is None:
                raise ValueError("Reference has no audio")
            if meta["gaps"] or meta["missing_pts"]:
                issue("REVIEW", "reference_timestamp_discontinuity")
            if (
                "timeline" in report["checks"]
                and abs(meta["end"] - float(report["timeline"]["duration"])) > 0.05
            ):
                issue("FAIL", "timeline_duration_mismatch", expected=meta["end"])
            same = info["packet_sha256"] == meta["packet_sha256"]
            report["same_audio_payload"] = same
            if args.packet_copy and not same:
                issue("FAIL", "audio_payload_changed")
            report["alignment"] = sound.alignment(
                ref, samples, args.offset, args.search, args.tolerance, issue
            )
    if args.baseline:
        old, oldinfo = sound.decoded(args.baseline, args.track)
        if oldinfo and info:
            report["same_baseline_audio_payload"] = (
                oldinfo["packet_sha256"] == info["packet_sha256"]
            )
            if oldinfo["channels"] != info["channels"] or oldinfo["rate"] != info["rate"]:
                issue("REVIEW", "audio_format_changed")
        if "retake" in report:
            reference, _ = sound.decoded(args.baseline_reference)
            if old is None or reference is None:
                raise ValueError("Retiming requires baseline audio")
            report["baseline_alignment"] = sound.alignment(
                reference, old, args.offset, args.search, args.tolerance, issue
            )
            old = sound.rebase(old, report["retake"])
        report["outside_audio"] = sound.audio_changes(old, samples, args.allow_audio, issue)


def main(argv):
    p = command()
    args = p.parse_args(argv)
    if args.action == "lock":
        files = fingerprints(args)
        if not files:
            p.error("Choose at least one reference input")
        with args.out.open("x", encoding="utf-8") as fp:
            json.dump(files, fp, indent=2)
        print(args.out)
        return 0
    if args.timeline and (args.silent or args.no_timeline):
        raise ValueError("Explicit timeline conflicts with --silent or --no-timeline")
    timeline, link = handoff.discover(args, sha)
    validate(args)
    import picture
    from review import write

    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = dict(
        name=args.video.name,
        status="INCOMPLETE",
        checks=[],
        issues=[],
        parameters={
            k: v
            for k, v in vars(args).items()
            if k not in ("action", "out", "video", "lock", "previous", *ROLES)
        },
    )

    def issue(level, code, at=None, **details):
        report["issues"].append(
            dict(level=level, code=code, at=round(at, 5) if at is not None else None, **details)
        )

    try:
        report["video_sha256"] = sha(args.video)
        files = report["inputs"] = fingerprints(args)
        report["checks"].append("hashes")
        if link:
            report["timeline"] = link
            if timeline:
                if (
                    link["sha256"] != files["timeline"]
                    or link["reference_sha256"] != files["reference"]
                ):
                    raise ValueError("Timeline inputs changed")
                report["checks"].append("timeline")
            else:
                issue("REVIEW", "ignored_timeline", reason=link["ignored"])
        plan = handoff.retake(args, files, timeline)
        if plan:
            report["retake"] = plan
        if args.lock:
            locked = json.loads(args.lock.read_text(encoding="utf-8-sig"))
            if not isinstance(locked, dict) or not locked or set(locked) - set(ROLES):
                raise ValueError("Invalid lock manifest")
            for name, value in locked.items():
                if files.get(name) != value:
                    issue("FAIL", "locked_input_changed_or_missing", role=name)
            report["locked_roles"] = list(locked)
            report["checks"].append("lock")
        events = report["events"] = cues.events(args.events, timeline, args.offset, issue)
        if args.words and files["words"] in (
            files["captions"],
            files.get("timeline"),
            (timeline or {}).get("draft_srt_sha256"),
        ):
            raise ValueError("Speech times must come from separate evidence")
        if args.captions:
            report["captions"], rows, words = cues.captions(args, issue, timeline)
            if (
                timeline
                and not args.words
                and files["captions"] == timeline.get("draft_srt_sha256")
            ):
                report["captions"]["speech_deltas"] = []
                issue("REVIEW", "generated_caption_draft")
        report["video"] = picture.scan(args, events, issue, report)
        report["checks"].append("video_decode")
        if args.baseline:
            report["checks"].append("revision")
        duration = report["video"]["end"]
        audio(args, report, issue)
        if report["audio"]:
            report["checks"].append("audio_decode")
        if "alignment" in report:
            report["checks"].append("voice_windows")
        if args.captions:
            cues.validate(rows, duration, issue, "caption")
            if args.words:
                cues.validate(words, duration, issue, "speech")
            report["checks"].append("caption_timing")
            if args.script:
                report["checks"].append("script")
            elif timeline:
                report["checks"].append("timeline_text")
            if args.words:
                report["checks"].append("speech_times")
            elif timeline and report["captions"]["speech_deltas"]:
                report["checks"].append("timeline_times")
        if events:
            cues.assess_events(events, duration, args.visual_tolerance, issue)
            report["checks"].append("event_plan")
            if any("roi" in e for e in events):
                report["checks"].append("roi_motion")
        if not args.silent and not args.reference:
            issue("REVIEW", "no_independent_sync_reference")
        if report["video_sha256"] != sha(args.video) or files != fingerprints(args):
            issue("FAIL", "input_changed_during_audit")
        if args.previous:
            report["recheck"] = handoff.recheck(args.previous, report)
        report["status"] = (
            "FAIL"
            if any(i["level"] == "FAIL" for i in report["issues"])
            else ("REVIEW" if report["issues"] else "PASS")
        )
    except Exception as exc:
        issue("ERROR", "incomplete_check", message=str(exc))
        print(str(exc), file=sys.stderr)
    write(args.out, report)
    print(
        json.dumps(
            dict(
                status=report["status"],
                issues=len(report["issues"]),
                report=str((args.out / "index.html").resolve()),
            ),
            ensure_ascii=False,
        )
    )
    return {"PASS": 0, "REVIEW": 1, "FAIL": 1, "INCOMPLETE": 2}[report["status"]]
