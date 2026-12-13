import numpy as np

from app import cleandetect as cd

SR = cd.SR


def song(seconds=30, seed=1, pitch=180):
    """Made-up 'song': a beat plus a wobbling voice-like tone stack that comes and goes like lines of a verse."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    lines = np.repeat(rng.uniform(0.3, 1.0, int(seconds * 2) + 1), SR // 2)[:len(t)]
    beat = (rng.standard_normal(len(t)) * 0.05) * (np.sin(2 * np.pi * 2 * t) > 0.6)
    bass = 0.2 * np.sin(2 * np.pi * 60 * t)
    f0 = pitch + 40 * np.sin(2 * np.pi * 0.7 * t)
    ph = 2 * np.pi * np.cumsum(f0) / SR
    voice = sum(0.08 / k * np.sin(k * ph) for k in range(1, 15)) * (0.6 + 0.4 * np.sin(2 * np.pi * 3.1 * t)) * lines
    return (beat + bass + voice + rng.standard_normal(len(t)) * 0.003).astype(np.float32), voice.astype(np.float32)


def run(xa, xb):
    fa, fb = cd.features(xa), cd.features(xb)
    lag = cd.align(fa["total"], fb["total"], 1.0 + abs(len(xa) - len(xb)) / SR)
    oa, ob, _ = cd._overlap(fa, fb, lag)
    spots = cd.diff_regions(oa, ob)
    votes = [j for s, e in spots for j in [cd.judge_spot(oa, ob, s, e)] if j]
    return lag, spots, cd.verdict(votes)


def censor(x, voice, spots, how):
    y = x.copy()
    for s in spots:
        a, b = int(s * SR), int((s + 0.4) * SR)
        y[a:b] -= voice[a:b]                         # take the vocal out
        if how == "bleep":
            y[a:b] += 0.3 * np.sin(2 * np.pi * 1000 * np.arange(b - a) / SR)
    return y


def test_muted_copy_is_clean_even_when_shifted_and_quieter():
    x, v = song()
    clean = censor(x, v, [5, 12, 20], "mute") * 0.8
    clean = np.r_[np.zeros(int(0.5 * SR), np.float32), clean]      # starts half a second later
    lag, spots, (who, how) = run(x, clean)
    assert abs(lag - 20) <= 1
    assert len(spots) == 3
    assert who == "a" and "muted" in how


def test_bleeped_copy_is_clean():
    x, v = song(seed=2)
    _, _, (who, how) = run(censor(x, v, [4, 9], "bleep"), x)
    assert who == "b" and "bleep" in how


def test_identical_copies_give_no_answer():
    x, _ = song(seed=3)
    _, spots, (who, _) = run(x, x.copy())
    assert spots == [] and who is None


def test_different_recordings_are_refused():
    a, _ = song(seed=4)
    b, _ = song(seed=5, pitch=260)
    fa, fb = cd.features(a), cd.features(b)
    oa, ob, _ = cd._overlap(fa, fb, cd.align(fa["total"], fb["total"]))
    assert cd.diff_regions(oa, ob) is None


def test_swear_words():
    assert cd.has_swear("I don't give a fuckin' thing")
    assert cd.has_swear("Motherfucker") and cd.has_swear("smoking weed")
    assert not cd.has_swear("first class, I assume")
    assert not cd.has_swear("")


def test_verdict():
    assert cd.verdict([("b", "muted"), ("b", "muted"), ("b", "swearing")])[0] == "a"
    assert cd.verdict([("a", "muted"), ("b", "muted")])[0] is None
    assert cd.verdict([])[0] is None
