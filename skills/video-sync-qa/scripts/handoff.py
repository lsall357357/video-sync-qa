"""Read optional v1 cue sheets locally. Their contents never grant edit permissions."""

import json
import math
from pathlib import Path

import cues


def read(path):
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Missing or oversized timeline")
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("schema") != "narration-timeline/v1":
        raise ValueError("Unknown timeline version")
    if doc.get("complete") is not True or not doc.get("cues"):
        raise ValueError("Timeline requires realignment")
    if not isinstance(doc["media"], dict) or not doc["media"]:
        raise ValueError("Missing media binding")
    duration = doc["duration"] = cues.number(doc["duration"])
    if not duration or not isinstance(doc["cues"], list):
        raise ValueError("Invalid timeline duration or cues")
    end = 0
    ids = set()
    for row in doc["cues"]:
        a, b = cues.number(row["start"]), cues.number(row["end"])
        if not (
            end <= a < b <= duration + 0.001
            and isinstance(row["id"], str)
            and row["id"]
            and row["id"] not in ids
            and isinstance(row["text"], str)
            and row["text"].strip()
            and row["timing"] in ("asr", "estimated", "verified")
        ):
            raise ValueError("Invalid timeline cue")
        row["start"], row["end"] = a, b
        ids.add(row["id"])
        end = b
    if "edit" in doc:
        edit = doc["edit"]
        start, old, new = (cues.number(edit[key]) for key in ("start", "old_end", "new_end"))
        if not (
            start < min(old, new)
            and new <= duration + 0.001
            and math.isclose(new - old, float(edit["shift_seconds"]), abs_tol=1e-6)
        ):
            raise ValueError("Invalid retake interval")
        edit.update(start=start, old_end=old, new_end=new, shift_seconds=new - old)
    json.dumps(doc, allow_nan=False)
    return doc


def discover(args, sha):
    """Only use the exact companion of an input or an explicitly selected file."""
    if args.silent or args.no_timeline:
        return None, None
    anchor = args.reference or args.video
    path = args.timeline or anchor.with_suffix(".timeline.json")
    if not args.timeline and (not path.exists() or path.is_symlink()):
        return None, None
    try:
        before = sha(path) if path.is_file() and path.stat().st_size <= 16 * 1024 * 1024 else None
        doc = read(path)
        if before != sha(path):
            raise ValueError("Timeline changed during loading")
        ref = args.reference
        if not ref:
            candidates = []
            for filename, expected in doc["media"].items():
                name = Path(filename)
                if (
                    name.name != filename
                    or name.suffix.lower() not in (".wav", ".mp3", ".flac", ".m4a")
                    or "\\" in filename
                    or ":" in filename
                ):
                    continue
                candidate = path.parent / name
                if (
                    candidate.is_file()
                    and not candidate.is_symlink()
                    and sha(candidate) == expected
                ):
                    candidates.append(candidate)
            if len(candidates) > 1 and len({p.stem for p in candidates}) == 1:
                candidates = [p for p in candidates if p.suffix.lower() == ".wav"]
            if len(candidates) != 1:
                raise ValueError("No unique local reference. Provide --reference")
            ref = candidates[0]
        digest = sha(ref)
        if digest not in doc["media"].values():
            raise ValueError("Timeline does not match the reference audio")
        args.reference = ref
        args.timeline = path
        if not args.captions:
            # Never treat generated subtitles as independent delivery evidence.
            options = [args.video.with_suffix(ext) for ext in (".srt", ".vtt")]
            options = [
                p
                for p in options
                if p.is_file() and not p.is_symlink() and sha(p) != doc.get("draft_srt_sha256")
            ]
            if len(options) == 1:
                args.captions = options[0]
        return doc, dict(
            source=path.name,
            sha256=before,
            reference_sha256=digest,
            count=len(doc["cues"]),
            duration=doc["duration"],
            edit=doc.get("edit"),
            measured=sum(c["timing"] != "estimated" for c in doc["cues"]),
        )
    except (KeyError, ValueError, TypeError, AttributeError, OSError, OverflowError) as exc:
        if args.timeline:
            raise ValueError(f"Unusable timeline: {exc}") from exc
        return None, {"ignored": str(exc)}


def recheck(old, report):
    """Compare only comparable runs. Never change a verdict from the old report."""
    from collections import Counter

    def key(item):
        return (item["code"], item.get("index"), item.get("id"), item.get("role"), item.get("at"))

    previous = json.loads(old.read_text(encoding="utf-8-sig"))
    json.dumps(previous, allow_nan=False)
    comparable = (
        previous.get("status") in ("PASS", "REVIEW", "FAIL")
        and previous.get("checks") == report["checks"]
        and previous.get("parameters") == json.loads(json.dumps(report["parameters"]))
        and previous.get("locked_roles") == report.get("locked_roles")
        and previous.get("inputs", {}).keys() == report["inputs"].keys()
    )
    changed = [k for k, v in report["inputs"].items() if previous.get("inputs", {}).get(k) != v]
    result = dict(
        comparable=comparable,
        changed_inputs=changed,
        same_video=previous.get("video_sha256") == report["video_sha256"],
    )
    if comparable:
        prior = Counter(map(key, previous["issues"]))
        current = Counter(map(key, report["issues"]))
        result.update(
            no_longer_seen=list((prior - current).elements()),
            repeated=list((prior & current).elements()),
            new=list((current - prior).elements()),
        )
    return result


def retake(args, files, doc):
    """Map one authorized replacement. The ledger alone is never permission."""
    if not args.baseline_reference:
        return None
    edit = (doc or {}).get("edit")
    if not args.baseline or not edit or files["baseline_reference"] != edit["parent_sha256"]:
        raise ValueError("Retimed comparison requires the baseline and matching parent recording")
    plan = {key: args.offset + edit[key] for key in ("start", "old_end", "new_end")}
    for allowed in (args.allow, args.allow_audio):
        if not any(a <= plan["start"] and b >= plan["new_end"] - 1e-6 for a, b in allowed):
            raise ValueError("Explicit picture and audio allowances must cover the retake")
    return plan
