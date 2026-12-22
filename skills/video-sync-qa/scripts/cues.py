"""Caption checks and explicit relationships between speech and visual cues."""

import json
import math
import re
import unicodedata
from pathlib import Path


def number(value):
    x = float(value)
    if not math.isfinite(x) or x < 0:
        raise ValueError("Time and threshold values must be finite and nonnegative")
    return x


def norm(s):
    # Keep numeric signs and decimal separators. Do not silently drop currency or percentages.
    s = unicodedata.normalize("NFKC", s).casefold()
    s = re.sub(r"(?<!\d)[.,]|[.,](?!\d)", "", s)
    return "".join(
        c
        for c in s
        if not c.isspace() and (not unicodedata.category(c).startswith("P") or c in "%+-.,/#@&")
    )


def seconds(code):
    parts = code.replace(",", ".").split(":")
    if len(parts) not in (2, 3) or any(number(v) >= 60 for v in parts[-2:]):
        raise ValueError("Invalid caption timestamp")
    return sum(number(p) * 60**i for i, p in enumerate(reversed(parts)))


def load(path, words=False):
    raw = Path(path).read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, dict):
            data = data.get("segments", data.get("cues", data.get("words")))
        if not isinstance(data, list):
            raise ValueError("Expected a cue array")
        for row in data:
            if isinstance(row, list):
                a, b, s = row
                yield number(a), number(b), str(s)
            else:
                for piece in (row.get("words") or [row]) if words else [row]:
                    s = piece["word"] if "word" in piece else piece["text"]
                    yield number(piece["start"]), number(piece["end"]), str(s)
    else:
        for block in re.split(r"\n[ \t]*\n+", raw.strip()):
            lines = block.strip().splitlines()
            if not lines or lines[0].startswith(("WEBVTT", "NOTE ", "STYLE", "REGION")):
                continue
            if "-->" not in lines[0]:
                lines = lines[1:]
            if not lines or "-->" not in lines[0]:
                raise ValueError("Malformed SRT or WebVTT block")
            left, right = lines[0].split("-->")
            if "-->" in "\n".join(lines[1:]):
                raise ValueError("Missing caption block separator")
            yield (
                seconds(left.strip()),
                seconds(right.strip().split()[0]),
                re.sub(r"<[^>]+>", "", "".join(lines[1:])),
            )


def validate(cues, duration, issue, role):
    prev = -1
    if not cues:
        issue("FAIL", role + "_empty")
    for i, (a, b, text) in enumerate(cues, 1):
        if a >= b or b > duration + 0.001 or not text.strip():
            issue("FAIL", role + "_invalid", a, index=i, end=b)
        if a < prev - 0.001:
            issue("FAIL", role + "_overlap", a, index=i)
        prev = b


def captions(args, duration, issue):
    cues = list(load(args.captions))
    validate(cues, duration, issue, "caption")
    texts = [norm(s) for a, b, s in cues]
    body = "".join(texts)
    if args.script:
        draft = norm(args.script.read_text(encoding="utf-8-sig"))
        if not draft or body != draft:
            i = next(
                (i for i, (a, b) in enumerate(zip(draft, body)) if a != b),
                min(len(draft), len(body)),
            )
            issue(
                "FAIL",
                "caption_text_differs",
                character=i,
                script=draft[max(i - 6, 0) : i + 18],
                captions=body[max(i - 6, 0) : i + 18],
            )
    pairs = []
    if args.words:
        words = list(load(args.words, True))
        validate(words, duration, issue, "speech")
        if "".join(norm(s) for a, b, s in words) != body or not body:
            issue("REVIEW", "speech_text_differs_no_time_mapping")
        else:
            pos = 0
            starts = {}
            ends = {}
            for a, b, s in words:
                if norm(s):
                    starts[pos] = a
                    pos += len(norm(s))
                    ends[pos] = b
            pos = 0
            for i, ((a, b, _), text) in enumerate(zip(cues, texts), 1):
                start = starts.get(pos)
                pos += len(text)
                end = ends.get(pos)
                if start is None or end is None or not text:
                    issue("REVIEW", "speech_boundary_unknown", a, index=i)
                    continue
                pairs.append([i, round(a - start, 4), round(b - end, 4)])
                if max(abs(a - start), abs(b - end)) > args.caption_tolerance:
                    issue(
                        "REVIEW",
                        "caption_speech_offset",
                        a,
                        index=i,
                        start_delta=round(a - start, 4),
                        end_delta=round(b - end, 4),
                    )
    return dict(count=len(cues), speech_deltas=pairs)


def events(path):
    if not path:
        return []
    items = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list) or not items:
        raise ValueError("Provide a nonempty JSON event array")
    result = []
    for item in items:
        key = item["id"]
        if not isinstance(key, str) or not key or any(x["id"] == key for x in result):
            raise ValueError("Each event needs a unique string id")
        cue = number(item.get("cue", item.get("expected")))
        e = dict(
            id=key, cue=cue, appear=number(item.get("appear", cue)), reason=item.get("reason", "")
        )
        for name in (
            "first_visible",
            "readable",
            "emphasis",
            "exit",
            "min_hold",
            "threshold",
            "pre",
            "post",
        ):
            if item.get(name) is not None:
                e[name] = number(item[name])
        if "roi" in item:
            x, y, w, h = map(number, item["roi"])
            if min(w, h) <= 0 or x + w > 1 or y + h > 1:
                raise ValueError("ROI must fit inside normalized picture coordinates")
            if not 0 < e.get("threshold", 8) <= 255:
                raise ValueError("Use a change threshold above zero and at most 255")
            e["roi"] = [x, y, w, h]
        result.append(e)
    return result


def assess_events(events, duration, tolerance, issue):
    for ev in events:
        key = ev["id"]
        planned = ev["appear"]
        cue = ev["cue"]
        if abs(planned - cue) > tolerance and not ev["reason"]:
            issue("REVIEW", "unexplained_visual_lead_or_delay", planned, id=key, cue=cue)
        times = [ev[k] for k in ("appear", "readable", "emphasis", "exit") if k in ev]
        if times != sorted(times) or max([cue, *times]) > duration or planned >= duration:
            issue("FAIL", "invalid_event_order_or_bounds", planned, id=key)
        if "roi" not in ev and "first_visible" not in ev:
            issue("REVIEW", "no_visual_measurement", planned, id=key)
        if "first_visible" in ev:
            delta = ev["first_visible"] - planned
            if abs(delta) > tolerance:
                issue(
                    "REVIEW",
                    "reported_visual_offset",
                    ev["first_visible"],
                    id=key,
                    delta=round(delta, 4),
                )
        if "roi" in ev:
            actual = ev.get("change_at")
            if actual is None:
                issue("REVIEW", "no_visual_change_measured", planned, id=key)
            elif abs(actual - planned) > tolerance:
                issue(
                    "REVIEW", "roi_change_offset", actual, id=key, delta=round(actual - planned, 4)
                )
        if "readable" in ev and "exit" in ev:
            ev["hold"] = round(ev["exit"] - ev["readable"], 4)
            if ev["hold"] < ev.get("min_hold", 0):
                issue(
                    "FAIL",
                    "short_reading_hold",
                    ev["readable"],
                    id=key,
                    hold=ev["hold"],
                    minimum=ev["min_hold"],
                )
        elif "min_hold" in ev:
            issue("REVIEW", "missing_readability_times", planned, id=key)
