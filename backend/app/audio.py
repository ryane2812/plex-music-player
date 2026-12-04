"""Trim and cut audio files (remove skits from the start, middle or end of a song).

Pure helpers (suggest_cuts, keep_from_cuts, parse_silences) are unit tested. The ffmpeg work is at the bottom.
Edits keep the format: the audio is copied without re-encoding when possible, so quality is not lost.
"""
import os
import re
import shutil
import subprocess
import tempfile
import uuid

SILENCE_NOISE_DB = -35
SILENCE_MIN_S = 0.35
MIN_KEEP_S = 0.2
MIN_RESULT_S = 5.0


def parse_silences(stderr: str, duration: float):
    """[(start, end)] from ffmpeg silencedetect output."""
    out, start = [], None
    for line in stderr.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
            continue
        m = re.search(r"silence_end:\s*([\d.]+)", line)
        if m and start is not None:
            out.append((start, min(float(m.group(1)), duration)))
            start = None
    if start is not None:
        out.append((start, duration))
    return out


def keep_from_cuts(duration: float, cuts):
    """The parts to keep, given the parts to remove. Merges overlaps, drops slivers shorter than MIN_KEEP_S."""
    spans = sorted((max(0.0, a), min(duration, b)) for a, b in cuts if b > a)
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    keep, pos = [], 0.0
    for a, b in merged:
        if a - pos >= MIN_KEEP_S:
            keep.append((pos, a))
        pos = max(pos, b)
    if duration - pos >= MIN_KEEP_S:
        keep.append((pos, duration))
    return keep


def suggest_cuts(duration: float, silences, outro_s=None):
    """Guess where skits might be, using silences as the boundaries. These are hints to check by ear.

    Speech is not detected, so quiet intros and natural breaks can be flagged too.
    """
    sil = sorted(silences)
    mids = [(a + b) / 2 for a, b in sil]
    long_gap = [(b - a) >= 0.7 for a, b in sil]
    out = []
    # intro: music or speech before the first long gap within the first minute
    for i, m in enumerate(mids):
        if long_gap[i] and 4 <= m <= 60:
            out.append({"start": 0.0, "end": round(m, 2), "kind": "intro",
                        "reason": f"{m:.0f}s of sound, then a gap: maybe an intro skit"})
            break
    # outro: the last long gap within the last 75 seconds
    for i in range(len(mids) - 1, -1, -1):
        if long_gap[i] and 4 <= duration - mids[i] <= 75:
            out.append({"start": round(mids[i], 2), "end": round(duration, 2), "kind": "outro",
                        "reason": f"{duration - mids[i]:.0f}s after a gap: maybe an outro skit"})
            break
    # middle: a short stretch fenced by two long gaps
    for i in range(len(mids) - 1):
        a, b = mids[i], mids[i + 1]
        if long_gap[i] and long_gap[i + 1] and 5 <= b - a <= 90 and a > 20 and duration - b > 20:
            out.append({"start": round(a, 2), "end": round(b, 2), "kind": "middle",
                        "reason": f"{b - a:.0f}s between two gaps: maybe an interlude or skit"})
    if outro_s and 0 < outro_s < duration - 2:
        near = min(mids, key=lambda m: abs(m - outro_s)) if mids else outro_s
        cut_at = near if abs(near - outro_s) <= 6 else outro_s
        out.append({"start": round(cut_at, 2), "end": round(duration, 2), "kind": "learned",
                    "reason": "you usually skip here (learned from your skips)"})
    return out


def validate_keep(duration: float, keep):
    """Return a cleaned list of (start, end) or raise ValueError."""
    clean = sorted((float(a), float(b)) for a, b in keep)
    prev = 0.0
    for a, b in clean:
        if a < 0 or b > duration + 0.5 or b - a < MIN_KEEP_S:
            raise ValueError("a kept section is out of range or too short")
        if a < prev - 0.001:
            raise ValueError("kept sections overlap")
        prev = b
    if sum(b - a for a, b in clean) < MIN_RESULT_S:
        raise ValueError("the result would be shorter than 5 seconds")
    return [(a, min(b, duration)) for a, b in clean]


# ---- ffmpeg ----

def _run(cmd, timeout=600):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def duration_of(path: str) -> float:
    r = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path], 60)
    return float(r.stdout.strip())


def detect_silences(path: str, duration: float):
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af",
              f"silencedetect=noise={SILENCE_NOISE_DB}dB:d={SILENCE_MIN_S}", "-f", "null", "-"], 300)
    return parse_silences(r.stderr, duration)


_REENCODE = {
    ".mp3": ["-c:a", "libmp3lame", "-q:a", "0"],
    ".flac": ["-c:a", "flac"],
    ".m4a": ["-c:a", "aac", "-b:a", "256k"],
    ".ogg": ["-c:a", "libvorbis", "-q:a", "8"],
    ".opus": ["-c:a", "libopus", "-b:a", "192k"],
}


def build_edited(path: str, keep, tmpdir: str) -> str:
    """Write the edited audio into tmpdir and return its path. Copies without re-encoding when it can."""
    ext = os.path.splitext(path)[1].lower()
    want = sum(b - a for a, b in keep)
    segs = []
    for i, (a, b) in enumerate(keep):
        seg = os.path.join(tmpdir, f"s{i}{ext}")
        r = _run(["ffmpeg", "-y", "-ss", f"{a:.3f}", "-i", path, "-t", f"{b - a:.3f}", "-map", "0:a", "-c", "copy", seg])
        if r.returncode != 0:
            segs = []
            break
        segs.append(seg)
    joined = os.path.join(tmpdir, f"joined{ext}")
    ok = False
    if segs:
        if len(segs) == 1:
            shutil.move(segs[0], joined)
            ok = True
        else:
            lst = os.path.join(tmpdir, "list.txt")
            with open(lst, "w") as f:
                f.writelines(f"file '{s}'\n" for s in segs)
            ok = _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined]).returncode == 0
        if ok:
            try:
                ok = abs(duration_of(joined) - want) < 1.5
            except Exception:
                ok = False
    if not ok:  # fall back to decoding and encoding again
        if ext not in _REENCODE:
            raise RuntimeError(f"cannot edit {ext} files")
        parts = "".join(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS[a{i}];" for i, (a, b) in enumerate(keep))
        names = "".join(f"[a{i}]" for i in range(len(keep)))
        r = _run(["ffmpeg", "-y", "-i", path, "-filter_complex", f"{parts}{names}concat=n={len(keep)}:v=0:a=1[out]",
                  "-map", "[out]", *_REENCODE[ext], joined])
        if r.returncode != 0:
            raise RuntimeError("ffmpeg could not write the edited file")
    # put the original tags and cover art back on the edited audio
    final = os.path.join(tmpdir, f"final{ext}")
    extra = ["-id3v2_version", "3"] if ext == ".mp3" else []
    r = _run(["ffmpeg", "-y", "-i", joined, "-i", path, "-map", "0:a", "-map", "1:v?", "-map_metadata", "1",
              "-c", "copy", "-disposition:v:0", "attached_pic", *extra, final])
    if r.returncode == 0 and os.path.exists(final):
        return final
    r = _run(["ffmpeg", "-y", "-i", joined, "-i", path, "-map", "0:a", "-map_metadata", "1", "-c", "copy", *extra, final])
    return final if r.returncode == 0 and os.path.exists(final) else joined


def replace_file(path: str, edited: str, trash_dir: str) -> str:
    """Move the original into the trash folder and put the edited file at the original path. Returns the trash path."""
    os.makedirs(trash_dir, exist_ok=True)
    trash_path = os.path.join(trash_dir, f"{uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
    shutil.move(path, trash_path)
    try:
        shutil.move(edited, path)
    except Exception:
        shutil.move(trash_path, path)  # put the original back
        raise
    return trash_path


def new_tmpdir(root: str) -> str:
    base = os.path.join(root, ".pmp-tmp")
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(dir=base)


# ---- zoomable waveform and exact-cut helper ----

def _pcm(path: str, start: float, end: float):
    from array import array
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.05, end - start):.3f}",
                        "-i", path, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=120)
    a = array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    return a


def peaks(path: str, start: float, end: float, n: int):
    """n loudness values (0..1) for the part of the song between start and end, for drawing a zoomed waveform."""
    a = _pcm(path, start, end)
    n = max(10, min(int(n), 1500))
    per = max(1, len(a) // n)
    out = []
    for i in range(n):
        seg = a[i * per:(i + 1) * per]
        v = max(max(seg), -min(seg)) / 32768.0 if len(seg) else 0.0
        out.append(round(min(1.0, v) ** 0.6, 3))
    return out


def quietest(path: str, t: float, window: float, duration: float) -> float:
    """The quietest spot within +-window seconds of t (nearest zero crossing), so a cut lands where nothing is playing."""
    lo = max(0.0, t - window)
    hi = min(duration, t + window)
    a = _pcm(path, lo, hi)
    if len(a) < 200:
        return t
    bucket = 40  # 5 ms at 8 kHz
    nb = len(a) // bucket
    en = [sum(abs(x) for x in a[i * bucket:(i + 1) * bucket]) / bucket for i in range(nb)]
    sm = [(en[max(0, i - 1)] + en[i] + en[min(nb - 1, i + 1)]) / 3 for i in range(nb)]
    centre = (t - lo) * 8000 / bucket
    span = max(1.0, window * 8000 / bucket)
    best = min(range(nb), key=lambda i: sm[i] * (1 + 0.3 * abs(i - centre) / span))
    s0, s1 = best * bucket, min(len(a) - 1, (best + 1) * bucket)
    zc = min(range(s0, max(s0 + 1, s1)), key=lambda j: abs(a[j]))
    for j in range(s0 + 1, s1):
        if (a[j - 1] <= 0 < a[j]) or (a[j - 1] >= 0 > a[j]):
            zc = j
            break
    return round(lo + zc / 8000.0, 3)


# ---- split one file into several songs ----

def validate_parts(duration: float, parts):
    """parts: [(start, end)] in seconds. Sorted, inside the file, not overlapping, each at least 1 second, at least two."""
    out = sorted((round(float(a), 3), round(float(b), 3)) for a, b in parts)
    if len(out) < 2:
        raise ValueError("a split needs at least two parts")
    last = 0.0
    for a, b in out:
        if a < last - 0.001 or b > duration + 0.5 or b - a < 1.0:
            raise ValueError("parts must be inside the song, not overlap, and be at least a second long")
        last = b
    return out


def cut_part(path: str, start: float, end: float, out_path: str) -> None:
    """Write seconds start..end of the song to out_path, with the original's tags and cover. Copies the audio when it can."""
    ext = os.path.splitext(path)[1].lower()
    extra = ["-id3v2_version", "3"] if ext == ".mp3" else []
    base = ["ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", path, "-t", f"{end - start:.3f}"]
    tail = ["-map_metadata", "0", "-disposition:v:0", "attached_pic", *extra, out_path]
    r = _run(base + ["-map", "0:a", "-map", "0:v?", "-c", "copy", *tail])
    ok = r.returncode == 0 and os.path.exists(out_path)
    if ok:
        try:
            ok = abs(duration_of(out_path) - (end - start)) < 1.5
        except Exception:
            ok = False
    if not ok:
        if ext not in _REENCODE:
            raise RuntimeError(f"cannot split {ext} files")
        r = _run(base + ["-map", "0:a", "-map", "0:v?", "-c:v", "copy", *_REENCODE[ext], *tail])
        if r.returncode != 0 or not os.path.exists(out_path):
            raise RuntimeError("ffmpeg could not write a part")
