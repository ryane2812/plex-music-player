"""Which of two identical-looking copies is the clean version? Listens to both and compares them.

1. Both files are decoded, lined up, and compared in short slices. A clean version is the explicit song with a few
   words muted, bleeped or reversed, so only a handful of short spots differ.
2. Each spot is judged from the sound: the copy that goes quiet there (muted) or plays a steady tone (bleeped) is
   the clean one.
3. Spots that can't be judged that way (reversed or dubbed words) are transcribed with a local Whisper model, and
   the copy where a swear word is heard is the explicit one.

Only a suggestion: the result is shown on the Duplicates page and you confirm before anything is trashed.
The pure helpers (features, align, diff_regions, judge_spot, verdict, has_swear) are unit tested with made-up audio.
"""
import os
import re
import subprocess
import threading
from datetime import datetime, timezone

import numpy as np

SR = 16000
FRAME = 800            # 50 ms slices
HOP = 400              # every 25 ms
HOP_S = HOP / SR
VOICE = (300.0, 3400.0)
MAX_SHIFT_S = 4.0      # copies can start up to this far apart
WHISPER_MODEL = os.environ.get("PREX_WHISPER_MODEL", "base")
WHISPER_DIR = os.environ.get("PREX_WHISPER_DIR", "/data/whisper")

# words a clean edit takes out. Stems match the start of a word ("fuck" finds "fucking"); the rest whole words only,
# so "ass" does not match "class" or "assume"
STEMS = ["fuck", "motherfuck", "shit", "bitch", "nigg", "pussy", "cunt", "asshole", "bullshit", "goddamn", "faggot"]
WORDS = ["damn", "dick", "dicks", "cock", "hoe", "hoes", "whore", "whores", "slut", "twat", "bastard", "ass", "dope",
         "weed", "coke", "kush", "blunt", "blunts", "molly", "perc", "percs", "xan", "xans"]
_SWEAR_RE = re.compile(r"\b(?:(?:" + "|".join(STEMS) + r")\w*|(?:" + "|".join(WORDS) + r"))\b", re.I)


# ---- pure helpers ----

def decode(path: str) -> np.ndarray:
    """Mono 16 kHz float samples of the whole file."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                       capture_output=True, timeout=300)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("could not decode " + os.path.basename(path))
    return np.frombuffer(r.stdout, dtype="<i2").astype(np.float32) / 32768.0


def _spectra(x: np.ndarray) -> np.ndarray:
    n = max(0, (len(x) - FRAME) // HOP + 1)
    if n == 0:
        return np.zeros((0, FRAME // 2 + 1), np.float32)
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    return (np.abs(np.fft.rfft(x[idx] * np.hanning(FRAME), axis=1)) ** 2).astype(np.float32)


def features(x: np.ndarray):
    """Per slice: total level, voice-band level (dB), and how tone-like the voice band is (0 noise .. 1 pure tone)."""
    s = _spectra(x)
    f = np.fft.rfftfreq(FRAME, 1 / SR)
    v = (f >= VOICE[0]) & (f <= VOICE[1])
    sv = s[:, v]
    vsum = sv.sum(axis=1) + 1e-12
    # a tone fills a couple of neighbouring bins, so count the strongest bin and its neighbours
    pk = sv.argmax(axis=1) if len(sv) else np.zeros(0, int)
    rows = np.arange(len(sv))
    near = sum(sv[rows, np.clip(pk + d, 0, sv.shape[1] - 1)] for d in (-2, -1, 0, 1, 2)) if len(sv) else np.zeros(0)
    return {"total": s.sum(axis=1), "voice_db": 10 * np.log10(vsum), "tone": near / vsum}


def align(a_total: np.ndarray, b_total: np.ndarray, max_shift_s: float = MAX_SHIFT_S) -> int:
    """How many slices b lags a (positive: b starts later), from the loudness curves. Music repeats itself, so a
    shift close to zero is preferred over an equally good one further away."""
    def prep(e):
        e = np.log10(np.maximum(e, e.max() * 1e-5 + 1e-12))   # silence at the start must not swamp the rest
        d = np.diff(e, prepend=e[:1])        # changes line up better than levels
        d = (d - d.mean()) / (d.std() + 1e-9)
        return np.clip(d, -3, 3)
    a, b = prep(a_total), prep(b_total)
    n = len(a) + len(b)
    m = 1 << (n - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(a, m) * np.conj(np.fft.rfft(b, m)), m)
    lim = int(max_shift_s / HOP_S)
    lags = np.r_[np.arange(0, lim + 1), np.arange(-lim, 0)]
    vals = c[lags % m] / (len(a) + 1e-9)
    vals = vals - 0.1 * np.abs(lags) / max(1, lim)
    return -int(lags[int(np.argmax(vals))])


def _overlap(fa: dict, fb: dict, lag: int):
    """The parts of both feature sets that cover the same moment."""
    if lag >= 0:
        a0, b0 = 0, lag
    else:
        a0, b0 = -lag, 0
    n = min(len(fa["voice_db"]) - a0, len(fb["voice_db"]) - b0)
    if n <= 0:
        return None, None, a0
    cut = lambda f, s: {k: v[s:s + n] for k, v in f.items()}
    return cut(fa, a0), cut(fb, b0), a0


def diff_regions(fa: dict, fb: dict, min_s=0.1, max_s=3.0, gap_s=0.15):
    """Short spots where the voice band of the two copies differs. [(start_slice, end_slice)] in a's slices.
    None when the copies differ almost everywhere (not the same recording)."""
    d = fa["voice_db"] - fb["voice_db"]
    loud = (fa["voice_db"] > fa["voice_db"].max() - 50) | (fb["voice_db"] > fb["voice_db"].max() - 50)
    if not loud.any():
        return []
    d = d - np.median(d[loud])                      # one copy may simply be a bit louder overall
    ad = np.abs(d)
    ad = np.convolve(ad, np.ones(3) / 3, mode="same")
    mad = np.median(np.abs(ad[loud] - np.median(ad[loud]))) + 1e-6
    thr = max(4.0, np.median(ad[loud]) + 6 * mad)
    hit = (ad > thr) & loud
    # a tone where the other copy has none also counts, even at the same level (bleeps)
    hit |= (np.abs(fa["tone"] - fb["tone"]) > 0.35) & loud
    if hit.mean() > 0.2:
        return None
    out, i, n, gap = [], 0, len(hit), int(gap_s / HOP_S)
    while i < n:
        if not hit[i]:
            i += 1
            continue
        j = i
        while j < n and (hit[j] or (j + gap < n and hit[j:j + gap + 1].any())):
            j += 1
        if out and i - out[-1][1] <= gap:
            out[-1] = (out[-1][0], j)
        else:
            out.append((i, j))
        i = j
    out = [(s, e) for s, e in out if min_s <= (e - s) * HOP_S <= max_s]
    return None if len(out) > 40 else out


def judge_spot(fa: dict, fb: dict, s: int, e: int):
    """Which copy is clean at this spot from the sound alone: ('a'|'b', 'muted'|'bleeped') or None."""
    ta, tb = float(np.median(fa["tone"][s:e])), float(np.median(fb["tone"][s:e]))
    if ta > 0.7 and ta - tb > 0.3:
        return "a", "bleeped"
    if tb > 0.7 and tb - ta > 0.3:
        return "b", "bleeped"
    va, vb = float(np.mean(fa["voice_db"][s:e])), float(np.mean(fb["voice_db"][s:e]))
    if va - vb <= -4:
        return "a", "muted"
    if vb - va <= -4:
        return "b", "muted"
    return None


def has_swear(text: str) -> bool:
    return bool(_SWEAR_RE.search(text or ""))


def verdict(votes):
    """votes: [('a'|'b' is clean, how)]. Returns ('a'|'b' explicit, summary) or (None, why)."""
    if not votes:
        return None, "the copies sound the same: maybe both explicit, or reversed words Prex couldn't hear"
    ca = [h for w, h in votes if w == "a"]
    cb = [h for w, h in votes if w == "b"]
    if ca and cb and max(len(ca), len(cb)) < 2 * min(len(ca), len(cb)):
        return None, "both copies sound censored in different places"
    clean, how = ("a", ca) if len(ca) > len(cb) else ("b", cb)
    kinds = {}
    for h in how:
        kinds[h] = kinds.get(h, 0) + 1
    words = {"muted": "muted words", "bleeped": "bleeps", "swearing": "explicit words heard in only one copy"}
    summary = ", ".join(f"{words.get(k, k)} at {n} spot{'s' if n > 1 else ''}" for k, n in kinds.items())
    return ("b" if clean == "a" else "a"), summary


# ---- Whisper (optional: skipped if the model can't load) ----

_model = None
_model_err = ""


def _whisper():
    global _model, _model_err
    if _model is None and not _model_err:
        try:
            from faster_whisper import WhisperModel
            _model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8", download_root=WHISPER_DIR)
        except Exception as e:  # noqa: BLE001
            _model_err = str(e)[:200]
    return _model


def _hear(x: np.ndarray) -> str:
    m = _whisper()
    if m is None:
        return ""
    segs, _ = m.transcribe(x, language="en", beam_size=1, vad_filter=False, condition_on_previous_text=False)
    return " ".join(s.text for s in segs)


# ---- one pair ----

def compare(path_a: str, path_b: str, use_whisper=True):
    """Returns ('a'|'b'|None, how). 'a' means path_a sounds explicit."""
    xa, xb = decode(path_a), decode(path_b)
    fa, fb = features(xa), features(xb)
    # the copies were grouped because their lengths match, so they can only be shifted by about that much
    lag = align(fa["total"], fb["total"], min(MAX_SHIFT_S, 1.0 + abs(len(xa) - len(xb)) / SR))
    oa, ob, a0 = _overlap(fa, fb, lag)
    if oa is None:
        return None, "could not line the copies up"
    spots = diff_regions(oa, ob)
    if spots is None:
        return None, "the copies differ all the way through (different recordings or mixes)"
    votes = []
    pad = int(0.7 / HOP_S)
    for s, e in spots:
        j = judge_spot(oa, ob, s, e)
        if j:
            votes.append(j)
            continue
        if not use_whisper:
            continue
        # transcribe the spot (with a little either side) in both copies
        sa, ea = (s + a0 - pad) * HOP, (e + a0 + pad) * HOP + FRAME
        sb, eb = (s + a0 - lag - pad) * HOP, (e + a0 - lag + pad) * HOP + FRAME
        try:
            ta, tb = _hear(xa[max(0, sa):ea]), _hear(xb[max(0, sb):eb])
        except Exception:  # noqa: BLE001
            continue
        if has_swear(ta) and not has_swear(tb):
            votes.append(("b", "swearing"))
        elif has_swear(tb) and not has_swear(ta):
            votes.append(("a", "swearing"))
    return verdict(votes)


# ---- background job over the tied duplicate groups ----

STATE = {"running": False, "done": 0, "total": 0, "error": ""}
_lock = threading.Lock()


def status():
    return {**STATE, "whisper": "unavailable: " + _model_err if _model_err else WHISPER_MODEL}


def run(pairs, resolve, save):
    """pairs: [(group_key, id_a, id_b)]; resolve(id) -> file path or None; save(key, explicit_id, clean_id, how)."""
    with _lock:
        if STATE["running"]:
            return False
        STATE.update(running=True, done=0, total=len(pairs), error="")
    global _model_err
    _model_err = ""            # try loading Whisper again on each run (the download may work now)

    def go():
        try:
            for key, ia, ib in pairs:
                try:
                    pa, pb = resolve(ia), resolve(ib)
                    if not pa or not pb:
                        save(key, None, None, "a file is not visible to Prex")
                    else:
                        w, how = compare(pa, pb)
                        ex, cl = (ia, ib) if w == "a" else (ib, ia) if w == "b" else (None, None)
                        save(key, ex, cl, how)
                except Exception as e:  # noqa: BLE001
                    save(key, None, None, "could not compare: " + str(e)[:120])
                STATE["done"] += 1
        except Exception as e:  # noqa: BLE001
            STATE["error"] = str(e)[:200]
        STATE["running"] = False

    threading.Thread(target=go, daemon=True).start()
    return True


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
