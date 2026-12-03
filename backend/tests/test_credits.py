from app import credits as c

KNOWN = {c.norm(n): str(i) for i, n in enumerate(
    ["Logic", "Eminem", "JAY-Z", "Kanye West", "Earth, Wind & Fire", "Simon & Garfunkel", "JAY-Z & Kanye West"])}
ID = {n: KNOWN[c.norm(n)] for n in ["Logic", "Eminem", "JAY-Z", "Kanye West", "Earth, Wind & Fire"]}


def test_feature_in_artist_tag():
    ids, owners = c.credited_ids("Homicide", "Logic feat. Eminem", "Logic", KNOWN)
    assert ids == [ID["Logic"], ID["Eminem"]] and owners == {ID["Logic"]}


def test_feature_in_title():
    ids, _ = c.credited_ids("Homicide (feat. Eminem)", "Logic", "Logic", KNOWN)
    assert ID["Eminem"] in ids


def test_with_only_counts_in_brackets():
    assert c.feature_names("Dancing with Myself", "Billy Idol") == []
    assert c.feature_names("Song [with Eminem]", "Logic") == ["Eminem"]


def test_combined_album_artist_splits_only_when_parts_known():
    _, owners = c.credited_ids("Otis", "JAY-Z & Kanye West", "JAY-Z & Kanye West", KNOWN)
    # the combined name is itself an artist in this library, so it is not split
    assert owners == {KNOWN[c.norm("JAY-Z & Kanye West")]}
    known = {k: v for k, v in KNOWN.items() if k != c.norm("JAY-Z & Kanye West")}
    _, owners = c.credited_ids("Otis", "JAY-Z & Kanye West", "JAY-Z & Kanye West", known)
    assert owners == {ID["JAY-Z"], ID["Kanye West"]}


def test_real_band_names_are_not_split():
    assert c.split_known("Earth, Wind & Fire", KNOWN) == ["Earth, Wind & Fire"]
    assert c.split_known("Some Band & Other", KNOWN) == []


def test_build_features_and_shared_albums():
    known_artists = [{"id": v, "name": n} for n, v in
                     [("Logic", "1"), ("Eminem", "2"), ("JAY-Z", "3"), ("Kanye West", "4")]]
    tracks = [
        {"id": "t1", "title": "Homicide", "artist": "Logic feat. Eminem", "album_artist": "Logic", "artist_id": "1",
         "album_id": "a1", "album": "Everybody", "dict": {"id": "t1"}},
        {"id": "t2", "title": "Otis", "artist": "JAY-Z & Kanye West", "album_artist": "JAY-Z & Kanye West",
         "artist_id": "9", "album_id": "a2", "album": "Watch the Throne", "dict": {"id": "t2"}},
    ]
    f, s = c.build(known_artists, tracks)
    assert [t["id"] for t in f["2"]] == ["t1"] and "1" not in f
    assert set(s) == {"3", "4"} and s["3"][0]["title"] == "Watch the Throne"
