"""Check the delivered timeline against a reference. Positive residual = late."""

import hashlib

import av
import numpy as np

RATE = 8000


def media(path):
    # Restrict the demuxer to local files and supported container formats.
    return av.open(
        str(path.resolve()),
        options={
            "protocol_whitelist": "file",
            "format_whitelist": "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,wav,flac,mp3,aiff,avi,ogg,aac,mpegts,mpeg",
        },
    )


def decoded(path, track=0):
    """Read mono PCM at media timestamps. Keep offsets and leading silence."""
    with media(path) as src:
        if not src.streams.audio:
            return None, {}
        if track >= len(src.streams.audio) or track < 0:
            raise ValueError("Audio stream index out of range")
        stream = src.streams.audio[track]
        origin = (src.start_time or 0) / av.time_base
        resample = av.AudioResampler(format="fltp", layout="mono", rate=RATE)
        chunks = []
        discontinuities = []
        hasher = hashlib.sha256()
        cursor = 0
        first = None
        missing = 0

        def append(frame):
            nonlocal cursor, first, missing
            if frame.time is None:
                missing += 1
                pos = cursor
            else:
                pos = round((frame.time - origin) * RATE)
            if first is None:
                first = pos / RATE
            elif abs(pos - cursor) > RATE * 0.003:
                discontinuities.append([cursor / RATE, pos / RATE])
            if abs(pos - cursor) > RATE * 600:
                raise ValueError("Excessive audio PTS jump")
            samples = frame.to_ndarray()[0]
            if pos > cursor:
                chunks.append(np.zeros(pos - cursor, dtype="f"))
            chunks.append(samples[max(0, cursor - pos) :].copy())
            cursor = max(cursor, pos + len(samples))

        for packet in src.demux(stream):
            hasher.update(bytes(packet))
            for frame in packet.decode():
                if frame.is_corrupt:
                    raise ValueError("Corrupt decoded audio frame")
                for converted in resample.resample(frame):
                    append(converted)
        for converted in resample.resample(None):
            append(converted)
        if not chunks or not cursor:
            raise ValueError("Empty audio stream")
        pcm = np.concatenate(chunks)
        if not np.isfinite(pcm).all():
            raise ValueError("Non-finite PCM")
        return pcm, dict(
            codec=stream.codec_context.name,
            track=track,
            tracks=len(src.streams.audio),
            rate=stream.codec_context.sample_rate,
            channels=stream.codec_context.channels,
            start=first,
            end=cursor / RATE,
            gaps=discontinuities,
            missing_pts=missing,
            peak=round(float(np.max(np.abs(pcm))), 6),
            packet_sha256=hasher.hexdigest(),
        )


def match(x, y):
    """Normalized cross-correlation for all complete placements of x within y."""
    x = x.astype("d")
    x -= x.mean()
    sx = np.linalg.norm(x)
    n = len(x)
    if sx < 0.0003 * np.sqrt(n) or len(y) < n:
        return None
    y = y.astype("d")
    size = 1 << (n + len(y) - 2).bit_length()
    cross = np.fft.irfft(np.fft.rfft(y, size) * np.fft.rfft(x[::-1], size), size)[n - 1 : len(y)]

    def rolling(a):
        cs = np.cumsum(np.r_[0.0, a])
        return cs[n:] - cs[:-n]

    scale = sx * np.sqrt(np.maximum(1e-12, rolling(y * y) - rolling(y) ** 2 / n))
    score = cross / scale
    best = int(np.argmax(score))
    peak = float(score[best])
    score[max(0, best - RATE // 40) : best + RATE // 40 + 1] = -2
    return best, peak, peak - float(score.max())


def local_matches(x, y, radius):
    # With small continuous clock errors a long waveform loses phase coherence.
    # Require independent, nonoverlapping anchors to agree within 10 ms.
    length = round(0.16 * RATE)
    found = []
    for pos in range(0, len(x) - length + 1, length * 2):
        hit = match(x[pos : pos + length], y[pos : pos + length + 2 * radius])
        if hit and hit[1] >= 0.7 and hit[2] >= 0.12:
            found.append(hit)
    if len(found) < 2 or max(v[0] for v in found) - min(v[0] for v in found) > RATE * 0.010:
        return None
    return (
        round(float(np.median([v[0] for v in found]))),
        min(v[1] for v in found),
        min(v[2] for v in found),
        len(found),
    )


def alignment(ref, actual, offset, search, tolerance, issue):
    radius = round(search * RATE)
    expected = round(offset * RATE)
    if expected >= len(actual):
        issue("FAIL", "reference_outside_cut", offset)
        return []
    short = (len(ref) + expected - len(actual)) / RATE
    if short > tolerance:
        issue("FAIL", "reference_truncated", len(actual) / RATE, missing_seconds=short)
    rows = []
    block = int(1.5 * RATE)
    for i in range(0, len(ref), block):
        x = ref[i : i + block]
        if len(x) < RATE * 0.20:
            if i:
                continue
            raise ValueError("Audio reference must be at least 200 ms")
        left = i + expected - radius
        right = i + expected + len(x) + radius
        if left >= len(actual):
            break
        y = np.pad(actual[max(0, left) : right], (max(0, -left), max(0, right - len(actual))))
        result = match(x, y)
        if result is None:
            continue
        peak, score, margin = result
        anchors = 0
        if 0.15 <= score < 0.55 and margin >= 0.08:
            local = local_matches(x, y, radius)
            if local:
                peak, score, margin, anchors = local
        residual = (peak - radius) / RATE
        t = (i + expected) / RATE
        reliable = score >= 0.55 and margin >= 0.04
        row = dict(
            at=t,
            residual_ms=round(1000 * residual, 3),
            correlation=round(score, 4),
            peak_margin=round(margin, 4),
            reliable=reliable,
            short_anchors=anchors,
        )
        rows.append(row)
        if (
            not reliable
            and i
            and len(ref) - i <= 2 * block
            and len(rows) >= 2
            and rows[-2]["reliable"]
        ):
            tail = ref[i:]
            # A decaying edge followed by silence is not an independent voice anchor.
            # Require the last substantive speech to match in an overlapping window.
            if (
                np.max(np.abs(tail)) < 0.02
                and np.max(np.abs(tail[RATE // 5 :]), initial=0) < 0.0003
                and np.sqrt(np.mean(tail**2)) < 0.001
            ):
                span = block // 2
                sx = ref[i - span : i + len(x)]
                sy = np.pad(
                    actual[max(0, left - span) : right],
                    (max(0, span - left), max(0, right - len(actual))),
                )
                hit = match(sx, sy)
                if hit and hit[1] >= 0.55 and hit[2] >= 0.04:
                    delta = (hit[0] - radius) / RATE
                    row.update(
                        coverage="quiet_tail",
                        residual_ms=None,
                        overlap_residual_ms=round(delta * 1000, 3),
                    )
                    if abs(delta) > tolerance:
                        issue("FAIL", "voice_offset", t, residual_ms=row["overlap_residual_ms"])
                    continue
        if not reliable:
            issue("REVIEW", "ambiguous_audio", t, correlation=row["correlation"])
        elif abs(residual) > tolerance:
            issue("FAIL", "voice_offset", t, residual_ms=row["residual_ms"])
    valid = [r for r in rows if r["reliable"]]
    if not valid:
        issue("REVIEW", "no_reliable_audio_match")
    elif len(valid) > 1:
        shift = valid[-1]["residual_ms"] - valid[0]["residual_ms"]
        if abs(shift) > tolerance * 1000:
            issue("FAIL", "voice_drift", valid[-1]["at"], change_ms=round(shift, 3))
    return rows


def audio_changes(before, after, allowed, issue):
    if (before is None) != (after is None):
        issue("FAIL", "audio_track_added_or_removed")
        return []
    if before is None:
        return []
    intervals = []
    if abs(len(before) - len(after)) > RATE * 0.05:
        issue("FAIL", "audio_length_changed", min(len(before), len(after)) / RATE)
    n = min(len(before), len(after))
    for i in range(0, n, RATE // 10):
        a = before[i : i + RATE // 10]
        b = after[i : i + RATE // 10]
        delta = np.abs(a[: len(b)] - b[: len(a)])
        for start, end in allowed:
            left = max(0, round(start * RATE) - i)
            right = min(len(delta), round(end * RATE) - i)
            if left < right:
                delta[left:right] = 0
        if np.sqrt(np.mean(delta**2)) > 0.001:
            if intervals and intervals[-1][1] == i / RATE:
                intervals[-1][1] = (i + len(delta)) / RATE
            else:
                intervals.append([i / RATE, (i + len(delta)) / RATE])
    for start, end in intervals:
        issue("REVIEW", "audio_changed_outside_edit", start, end=end)
    return intervals


def rebase(before, plan):
    """Keep comparison PCM outside the edit, skipping the two different takes."""
    a, b, c = [round(plan[k] * RATE) for k in ("start", "old_end", "new_end")]
    if not (a < b <= len(before) and a < c):
        raise ValueError("Retake exceeds baseline sound")
    return np.concatenate((before[:a], np.zeros(c - a, dtype=before.dtype), before[b:]))
