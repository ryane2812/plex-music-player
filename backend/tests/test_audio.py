import pytest

from app import audio


def test_parse_silences():
    text = "[silencedetect] silence_start: 12.5\n[silencedetect] silence_end: 14.1 | silence_duration: 1.6\n[silencedetect] silence_start: 200.0"
    assert audio.parse_silences(text, 210.0) == [(12.5, 14.1), (200.0, 210.0)]


def test_keep_from_cuts_merges_and_drops_slivers():
    assert audio.keep_from_cuts(100, [(10, 20)]) == [(0, 10), (20, 100)]
    assert audio.keep_from_cuts(100, [(0, 15)]) == [(15, 100)]
    assert audio.keep_from_cuts(100, [(85, 100)]) == [(0, 85)]
    assert audio.keep_from_cuts(100, [(10, 30), (25, 40)]) == [(0, 10), (40, 100)]
    assert audio.keep_from_cuts(100, [(10, 99.9)]) == [(0, 10)]


def test_suggest_cuts_finds_intro_middle_outro():
    sil = [(14, 16), (80, 82), (130, 132), (200, 203)]
    kinds = {s["kind"] for s in audio.suggest_cuts(240, sil)}
    assert {"intro", "outro"} <= kinds
    middle = [s for s in audio.suggest_cuts(240, sil) if s["kind"] == "middle"]
    assert any(abs(s["start"] - 81) < 1 and abs(s["end"] - 131) < 1 for s in middle)


def test_suggest_uses_learned_outro_point():
    s = audio.suggest_cuts(240, [], outro_s=225)
    assert s[0]["kind"] == "learned" and s[0]["start"] == 225


def test_validate_keep():
    assert audio.validate_keep(100, [(0, 40), (50, 100)]) == [(0, 40), (50, 100)]
    with pytest.raises(ValueError):
        audio.validate_keep(100, [(0, 60), (50, 100)])
    with pytest.raises(ValueError):
        audio.validate_keep(100, [(0, 3)])


def test_validate_parts():
    import pytest
    from app import audio
    assert audio.validate_parts(100.0, [(50, 99), (0, 49)]) == [(0.0, 49.0), (50.0, 99.0)]
    with pytest.raises(ValueError):
        audio.validate_parts(100.0, [(0, 60), (50, 99)])   # overlap
    with pytest.raises(ValueError):
        audio.validate_parts(100.0, [(0, 99)])             # only one part
    with pytest.raises(ValueError):
        audio.validate_parts(100.0, [(0, 0.5), (1, 50)])   # too short
