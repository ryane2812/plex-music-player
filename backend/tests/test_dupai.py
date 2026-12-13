import time

from app import dupai


def grp(key, *items):
    return {"key": key, "items": [dict(id=i[0], artist="Action Bronson", title="Song", album=i[1], release=i[2],
                                       duration_s=164, codec="mp3", bitrate=260, plays=0, path=f"/m/{i[1]}/Song.mp3", **(i[3] if len(i) > 3 else {}))
                                  for i in items]}


G1 = grp("1,2", ("1", "Song", "single"), ("2", "Blue Chips 7000", "album"))
G2 = grp("3,4", ("3", "Live at X", "album"), ("4", "Studio LP", "album"))
G3 = grp("5,6", ("5", "LP", "album", {"guess": "clean"}), ("6", "Single", "single", {"guess": "explicit"}))


def test_prompt_labels_groups_and_states_the_explicit_rule():
    p = dupai.build_prompt([G1, G3])
    assert "g1: Action Bronson - Song" in p and "g2:" in p and "(single)" in p
    assert "must keep one of: 6" in p


def test_parse_maps_labels_and_enforces_rules():
    reply = ('{"groups": [{"group": "g1", "verdict": "same", "keep": "2", "sure": "high", "reason": "album copy"},'
             '{"group": "g2", "verdict": "different", "keep": "3", "reason": "live"},'
             '{"group": "g3", "verdict": "same", "keep": "5", "reason": "album wins"},'
             '{"group": "g9", "verdict": "same"}]}')
    got = dupai.parse_reply(reply, [G1, G2, G3])
    assert got["1,2"] == {"verdict": "same", "keep": "2", "sure": "high", "reason": "album copy"}
    assert got["3,4"]["verdict"] == "different" and got["3,4"]["keep"] is None
    assert got["5,6"]["keep"] is None           # the model tried to keep the clean copy
    assert len(got) == 3


def test_bad_reply_gives_nothing():
    assert dupai.parse_reply("sorry", [G1]) == {}


def test_job_runs_in_chunks(monkeypatch):
    monkeypatch.setattr(dupai, "CHUNK", 1)
    saved, calls = {}, []

    def ask(text):
        calls.append(text)
        return '{"groups": [{"group": "g1", "verdict": "same", "keep": null, "reason": "r"}]}'
    assert dupai.start([G1, G2], ask, lambda k, a: saved.__setitem__(k, a))
    while dupai.status()["running"]:
        time.sleep(0.01)
    assert len(calls) == 2 and set(saved) == {"1,2", "3,4"}
