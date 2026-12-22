"""Stream actual frames. Keep small review images, never a full in-memory film."""

import math
from itertools import zip_longest

import av
import numpy as np
from PIL import Image
from sound import media


def frames(container, stream):
    origin = (container.start_time or 0) / av.time_base
    for frame in container.decode(stream):
        if frame.time is None or frame.is_corrupt:
            raise ValueError("Corrupt or untimed video frame")
        yield frame.time - origin, frame


def thumbnail(frame):
    return frame.reformat(width=192, height=108, format="rgb24").to_ndarray().astype("int16")


def still(frame):
    scale = min(640 / frame.width, 480 / frame.height, 1)
    img = frame.reformat(
        width=max(1, round(scale * frame.width)),
        height=max(1, round(scale * frame.height)),
        format="rgb24",
    ).to_image()
    if frame.rotation:
        img = img.rotate(frame.rotation, expand=True)
    return img


def capture(out, items, t, frame, label, prior=None):
    if len(items) >= 96:
        return
    dest = f"frame-{len(items):03d}.jpg"
    img = still(frame)
    if prior is not None:
        base = still(prior)
        pair = Image.new(
            "RGB", (base.width + img.width + 3, max(base.height, img.height)), "#303840"
        )
        pair.paste(base)
        pair.paste(img, (base.width + 3, 0))
        img = pair
    img.save(out / dest, quality=90)
    items.append(dict(at=round(t, 5), label=label, file=dest, comparison=prior is not None))


def region_changes(events, t, pixels, refs):
    changed = []
    for e in events:
        if "roi" not in e or "change_at" in e:
            continue
        at = e["appear"]
        if not at - e.get("pre", 0.6) <= t <= at + e.get("post", 0.8):
            continue
        x, y, w, h = e["roi"]
        patch = pixels[
            int(y * 108) : math.ceil((y + h) * 108), int(x * 192) : math.ceil((x + w) * 192)
        ]
        if e["id"] not in refs:
            refs[e["id"]] = patch.copy()
        ref = refs[e["id"]]
        change = float(np.mean(np.abs(patch - ref)))
        if change > 0 and change >= e.get("threshold", 8):
            e["change_at"] = round(t, 5)
            e["change_score"] = round(change, 2)
            changed.append(e["id"] + " / measured change")
    return changed


def schedule(args, events, duration):
    times = [(0.0, "opening")]
    for t in args.at:
        times.append((t, "requested"))
    for e in events:
        t = e["appear"]
        for x, phase in [
            (max(0, t - 0.12), "before"),
            (t, "onset"),
            (e["cue"], "speech"),
            (e.get("first_visible"), "reported first visible"),
            (e.get("readable", t + 0.20), "readable" if "readable" in e else "transition"),
            (e.get("emphasis"), "emphasis"),
            (e.get("exit"), "exit"),
        ]:
            if x is not None:
                times.append((x, e["id"] + " / " + phase))
    for a, b in args.allow + args.allow_audio:
        for t in (max(0, a - 0.12), a, (a + b) / 2, b, b + 0.12):
            times.append((t, "edit boundary"))
    if duration:
        times.extend((duration * k / 6, "overview") for k in range(1, 6))
    return sorted(times, reverse=True)


def scan(args, events, issue, report):
    with media(args.video) as current:
        if not current.streams.video:
            raise ValueError("No video stream")
        stream = current.streams.video[0]
        if len(current.streams.video) > 1:
            issue("REVIEW", "multiple_video_streams_first_selected")
        if args.baseline:
            with media(args.baseline) as old:
                if not old.streams.video:
                    raise ValueError("No video in baseline")
                return compare(current, stream, old, args, events, issue, report)
        return compare(current, stream, None, args, events, issue, report)


def compare(current, stream, old, args, events, issue, report):
    expected = float(stream.duration * stream.time_base) if stream.duration else None
    fps = float(stream.average_rate or stream.guessed_rate or 0)
    plan = schedule(args, events, expected)
    shots = report["stills"] = []
    baseline = frames(old, old.streams.video[0]) if old else ()
    count = 0
    changes = []
    refs = {}
    prev = None
    last = None
    last_pts = None
    misaligned = False
    earliest = None
    outside = False
    black = None
    frozen = None
    steps = []
    last_still = -2
    for current_frame, prior in zip_longest(frames(current, stream), baseline):
        if current_frame is None:
            misaligned = True
            issue("FAIL", "baseline_longer", prior[0])
            break
        t, frame = current_frame
        if not count:
            earliest = t
            size = [frame.width, frame.height]
            rotation = frame.rotation
            if rotation and any("roi" in e for e in events):
                issue("REVIEW", "roi_uses_coded_orientation", t)
            if abs(t) > 0.05:
                issue("REVIEW", "video_start", t)
        elif last_pts is not None:
            step = t - last_pts
            if step <= 0:
                issue("FAIL", "non_monotone_pts", t)
            if fps and step > max(2.1 / fps, 0.1):
                issue("REVIEW", "long_frame_interval", last_pts, seconds=round(step, 4))
            steps.append(step)
            if [frame.width, frame.height] != size:
                raise ValueError("Variable frame size")
        count += 1
        pixels = thumbnail(frame)
        labels = region_changes(events, t, pixels, refs)
        if pixels.max() < 18:
            if black is None:
                black = t
                labels.append("dark")
        elif black is not None:
            if t - black >= 0.2:
                issue("REVIEW", "black_interval", black, end=round(t, 4))
            black = None
        if prev is not None and np.mean(np.abs(pixels - prev)) < 0.08:
            if frozen is None:
                frozen = last_pts
            if frozen is not None and last_pts - frozen < args.freeze <= t - frozen:
                labels.append("static")
        else:
            if frozen is not None and t - frozen >= args.freeze:
                issue("REVIEW", "static_interval", frozen, end=round(t, 4))
            frozen = None
        if old and not misaligned:
            if (
                not prior
                or abs(prior[0] - t) > 0.002
                or [prior[1].width, prior[1].height] != size
                or prior[1].rotation != rotation
            ):
                issue("FAIL", "baseline_geometry_or_timing_changed", t)
                misaligned = True
            else:
                diff = np.abs(pixels - thumbnail(prior[1]))
                changed = float(diff.mean()) > 0.9 or np.mean(diff.max(axis=2) > 25) > 0.0015
                unexpected = changed and not any(a <= t < b for a, b in args.allow)
                if unexpected:
                    if not outside:
                        changes.append(
                            {"start": round(t, 5), "last_frame": round(t, 5), "frames": 1}
                        )
                        labels.append("outside edit")
                    else:
                        changes[-1].update(last_frame=round(t, 5), frames=changes[-1]["frames"] + 1)
                outside = unexpected
        while plan and plan[-1][0] <= t + 0.000001:
            labels.append(plan.pop()[1])
        if labels and (len(shots) < 94 or "outside edit" in labels):
            capture(
                args.out,
                shots,
                t,
                frame,
                ", ".join(labels),
                prior[1] if prior and not misaligned else None,
            )
            last_still = t
        prev = pixels
        last_pts = t
        last = frame
    if not count:
        raise ValueError("No decoded frames")
    duration = last_pts + float(last.duration * last.time_base if last.duration else 1 / (fps or 1))
    if last_still != last_pts:
        capture(args.out, shots, last_pts, last, "last frame")
    if len(shots) >= 94:
        issue("REVIEW", "still_limit_reached")
    for at in args.at:
        if at > last_pts:
            issue("REVIEW", "requested_frame_past_last_pts", at)
    for a, b in args.allow + args.allow_audio:
        if b > duration + 0.001:
            issue("FAIL", "edit_range_exceeds_duration", a, end=b)
    if black is not None and duration - black >= 0.2:
        issue("REVIEW", "black_interval", black, end=duration)
    if frozen is not None and duration - frozen >= args.freeze:
        issue("REVIEW", "static_interval", frozen, end=duration)
    if stream.frames and count != stream.frames:
        issue("FAIL", "declared_frame_count_mismatch", declared=stream.frames, decoded=count)
    if expected and abs(duration - earliest - expected) > max(0.05, 1.5 / (fps or 30)):
        issue("FAIL", "declared_duration_mismatch", declared=expected, decoded=duration - earliest)
    if args.size and args.size != size:
        issue("FAIL", "resolution_mismatch", expected=args.size)
    if args.frames and count != args.frames:
        issue("FAIL", "unexpected_frame_count", expected=args.frames)
    if args.fps and (
        abs(args.fps - fps) > 0.01 or any(abs(s - 1 / args.fps) > 0.0011 for s in steps)
    ):
        issue("FAIL", "cadence_mismatch", expected=args.fps)
    if args.duration and abs(args.duration - duration) > max(0.002, 1 / (fps or 30)):
        issue("FAIL", "duration_mismatch", expected=args.duration)
    if old:
        report["outside_edits"] = changes
        report["comparison_complete"] = not misaligned and prior is not None
        for c in changes:
            issue(
                "REVIEW",
                "picture_changed_outside_edit",
                c["start"],
                frames=c["frames"],
                last_frame=c["last_frame"],
            )
    return dict(
        codec=stream.codec_context.name,
        size=size,
        rotation=rotation,
        frames=count,
        fps=round(fps, 6),
        first_pts=earliest,
        end=round(duration, 6),
        min_step=min(steps, default=None),
        max_step=max(steps, default=None),
    )
