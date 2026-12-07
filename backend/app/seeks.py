"""Learn where to cut a song from where you skip ahead inside it (clicking the waveform)."""
from statistics import median

MIN_JUMP = 8.0       # seconds: shorter hops are scrubbing, not skipping something
SAME = 3.0           # seconds: skips this close together count as the same skip


def _mmss(s):
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}"


def skip_suggestions(events, duration=None, limit=5):
    """events: [(from_s, to_s)]. Returns cut suggestions for the trim tool, most repeated first."""
    jumps = sorted((f, t) for f, t in events if t - f >= MIN_JUMP and f >= 0)
    clusters = []
    for f, t in jumps:
        for c in clusters:
            if abs(c["f"][0] - f) <= SAME and abs(c["t"][0] - t) <= SAME:
                c["f"].append(f)
                c["t"].append(t)
                break
        else:
            clusters.append({"f": [f], "t": [t]})
    out = []
    for c in clusters:
        a, b = median(c["f"]), median(c["t"])
        if duration:
            b = min(b, duration)
        n = len(c["f"])
        out.append({"start": round(a, 2), "end": round(b, 2), "kind": "skips", "count": n,
                    "reason": f"You skipped from {_mmss(a)} to {_mmss(b)} here {n} time{'s' if n != 1 else ''}"})
    out.sort(key=lambda s: -s["count"])
    return out[:limit]
