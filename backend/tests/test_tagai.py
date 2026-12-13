import time

from app import tagai


SONGS = [{"id": "11", "path": "/music/Unknown/04Starwars.mp3", "current": {"artist": "04Starwars", "title": "04Starwars"},
          "guess": {"artist": "Unknown", "title": "04Starwars"},
          "matches": [{"artist": "Action Bronson", "title": "Starwars", "album": "Mr. Wonderful", "track": "4", "year": "2015", "type": "Album"}]},
         {"id": "12", "path": "/music/x/@joerogan.mp3", "current": {}, "guess": {}}]


def test_prompt_lists_every_song_and_its_matches():
    p = tagai.build_prompt(SONGS)
    assert "id: 11" in p and "id: 12" in p and "Mr. Wonderful" in p and "none found" in p


def test_parse_reply_keeps_only_asked_ids_and_cleans_values():
    reply = ('<think>hmm</think> sure: {"songs": [{"id": "11", "artist": " Action  Bronson", "album": "Mr. Wonderful", '
             '"title": "Starwars", "track": "4/13", "sure": "HIGH", "reason": "MusicBrainz match"},'
             '{"id": "99", "artist": "x"}]}')
    got = tagai.parse_reply(reply, {"11", "12"})
    assert list(got) == ["11"]
    assert got["11"]["artist"] == "Action Bronson" and got["11"]["tracknumber"] == 4 and got["11"]["sure"] == "high"


def test_parse_reply_survives_a_cut_off_answer():
    reply = '{"songs": [{"id": "11", "title": "Starwars", "track": 4}, {"id": "12", "title": "Joe'
    assert set(tagai.parse_reply(reply, {"11", "12"})) == {"11"}
    assert tagai.parse_reply("no json here", {"11"}) == {}


def test_job_asks_in_chunks_and_collects(monkeypatch):
    monkeypatch.setattr(tagai, "_mb_search", lambda a, t, limit=4: [])
    monkeypatch.setattr(tagai, "CHUNK", 1)
    calls = []

    def ask(text):
        calls.append(text)
        sid = "11" if "id: 11" in text else "12"
        return '{"songs": [{"id": "%s", "title": "T%s", "sure": "low", "reason": "r"}]}' % (sid, sid)
    assert tagai.start("t", [dict(s) for s in SONGS], ask)
    while tagai.status("t")["running"]:
        time.sleep(0.01)
    st = tagai.status("t")
    assert len(calls) == 2 and set(st["results"]) == {"11", "12"} and st["done"] == 2
