from app import merge as m


def test_parse_credit():
    assert m.parse_credit("Action Bronson Feat. Chance the Rapper") == (["Action Bronson"], ["Chance the Rapper"])
    assert m.parse_credit("Action Bronson x Party Supplies") == (["Action Bronson", "Party Supplies"], [])
    assert m.parse_credit("A & B feat. C, D") == (["A", "B"], ["C", "D"])
    assert m.parse_credit("Logic ft. Eminem") == (["Logic"], ["Eminem"])
    # "x" inside a word is not a separator
    assert m.parse_credit("Xzibit") == (["Xzibit"], [])
    assert m.parse_credit("Lil Nas X") == (["Lil Nas X"], [])


def test_others_for_features_and_collabs():
    assert m.others_for("Action Bronson", "Action Bronson Feat. Chance the Rapper") == [("Chance the Rapper", "feat")]
    assert m.others_for("Action Bronson", "Action Bronson x Party Supplies") == [("Party Supplies", "with")]
    # the user can pick the other name as the main artist
    assert m.others_for("Party Supplies", "Action Bronson x Party Supplies") == [("Action Bronson", "with")]
    # a typo merge moves nothing into the title
    assert m.others_for("Action Bronson", "Action Bronsen") is None
    # a combined name that does not contain the main artist
    assert m.others_for("Logic", "JAY-Z & Kanye West") is None


def test_new_title():
    assert m.new_title("Baby Blue", [("Chance the Rapper", "feat")]) == "Baby Blue (feat. Chance the Rapper)"
    assert m.new_title("Blue Chips", [("Party Supplies", "with")]) == "Blue Chips (with Party Supplies)"
    assert m.new_title("Song", [("B", "feat"), ("C", "feat")]) == "Song (feat. B & C)"
    # already credited: not added twice
    assert m.new_title("Baby Blue (feat. Chance the Rapper)", [("Chance the Rapper", "feat")]) == "Baby Blue (feat. Chance the Rapper)"


def test_plan_song_fold():
    song = {"title": "Baby Blue", "artist": "Action Bronson Feat. Chance the Rapper",
            "album_artist": "Action Bronson Feat. Chance the Rapper"}
    assert m.plan_song("Action Bronson", song, "Action Bronson Feat. Chance the Rapper") == {
        "artist": "Action Bronson", "albumartist": "Action Bronson", "title": "Baby Blue (feat. Chance the Rapper)"}
    typo = {"title": "Easy Rider", "artist": "Action Bronsen", "album_artist": "Action Bronsen"}
    assert m.plan_song("Action Bronson", typo, "Action Bronsen") == {"artist": "Action Bronson", "albumartist": "Action Bronson"}


def test_plan_song_tag_fix_under_main():
    song = {"title": "Terry", "artist": "Action Bronson feat. Big Body Bes", "album_artist": "Action Bronson"}
    assert m.needs_tag_fix("Action Bronson", song["artist"])
    assert m.plan_song("Action Bronson", song, None) == {"artist": "Action Bronson", "title": "Terry (feat. Big Body Bes)"}
    clean = {"title": "Actin Crazy", "artist": "Action Bronson", "album_artist": "Action Bronson"}
    assert not m.needs_tag_fix("Action Bronson", "Action Bronson")
    assert m.plan_song("Action Bronson", clean, None) == {}


def _a(i, name, count=1):
    return {"id": str(i), "name": name, "count": count}


def test_rule_groups():
    arts = [_a(1, "Action Bronson", 214), _a(2, "Action Bronson Feat. Chance the Rapper"),
            _a(3, "Action Bronson x Party Supplies", 4), _a(4, "Earth, Wind & Fire", 20), _a(5, "Logic ft. Eminem"),
            _a(6, "Logic", 90)]
    g = m.rule_groups(arts)
    assert sorted(f["id"] for f in g["1"]) == ["2", "3"]
    assert [f["id"] for f in g["6"]] == ["5"]
    # no part of "Earth, Wind & Fire" is in the library, so it is left alone
    assert all("4" not in [f["id"] for f in fs] for fs in g.values())
    # a kept artist is never folded
    assert "6" not in m.rule_groups(arts, keep={"logic ft. eminem"})


def test_near_pairs():
    arts = [_a(1, "Action Bronson", 214), _a(2, "Action Bronsen", 2), _a(3, "The Weeknd", 50), _a(4, "Weeknd", 3),
            _a(5, "Big K.R.I.T.", 30), _a(6, "Big KRIT", 6), _a(7, "Nas", 40), _a(8, "NAV", 4), _a(9, "Drake", 80)]
    pairs = {(a["name"], b["name"]): (kind, why) for a, b, kind, why in m.near_pairs(arts)}
    assert pairs[("Action Bronson", "Action Bronsen")] == ("close", "One letter apart")
    assert pairs[("The Weeknd", "Weeknd")] == ("exact", 'Same apart from a leading "The"')
    assert pairs[("Big K.R.I.T.", "Big KRIT")] == ("exact", "Same apart from punctuation")
    assert pairs[("Nas", "NAV")][0] == "close"
    assert not any("Drake" in k for k in pairs)


def test_suggestions_skip_dismissed_and_keep_hints():
    arts = [_a(1, "Nas", 40), _a(2, "NAV", 4), _a(3, "Logic", 90), _a(4, "Logic ft. Eminem", 1)]
    k = m.pair_key("Nas", "NAV")
    s = m.suggestions(arts, hints={k: {"same": False, "reason": "two rappers"}})
    near = [x for x in s if x["kind"] == "near"][0]
    assert near["hint"]["same"] is False and not near["exact"]
    assert [x for x in s if x["kind"] == "rule"][0]["main"]["name"] == "Logic"
    assert not [x for x in m.suggestions(arts, dismissed={k}) if x["kind"] == "near"]


def test_parse_hints():
    pairs = [("Nas", "NAV"), ("Big KRIT", "Big K.R.I.T.")]
    reply = 'Sure. [{"n": 1, "same": false, "reason": "different rappers"}, {"n": 2, "same": true, "reason": "same"}, {"n": 9, "same": true}]'
    h = m.parse_hints(reply, pairs)
    assert h[m.pair_key("Nas", "NAV")] == {"same": False, "reason": "different rappers"}
    assert h[m.pair_key("Big KRIT", "Big K.R.I.T.")]["same"] is True
    assert len(h) == 2
    assert m.parse_hints("no json here", pairs) == {}


def test_find_duplicate():
    main_songs = [{"id": "10", "title": "Contemporary Man", "album": "Blue Chips 2"},
                  {"id": "11", "title": "Contemporary Man", "album": "Another Album"}]
    song = {"id": "20", "title": "Contemporary Man", "album": "Blue Chips 2"}
    assert m.find_duplicate(song, "Contemporary Man (with Party Supplies)", main_songs)["id"] == "10"
    assert m.find_duplicate({**song, "album": "Blue Chips 3"}, "Contemporary Man", main_songs) is None
