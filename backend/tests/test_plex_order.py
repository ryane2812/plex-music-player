from app import plex


def test_albums_come_in_release_order_with_unknown_years_last():
    albums = [{"title": "C", "year": 2018}, {"title": "A", "year": None}, {"title": "B", "year": 2012}, {"title": "a2", "year": 2012}]
    out = [a["title"] for a in plex.in_release_order(albums)]
    assert out == ["a2", "B", "C", "A"]
