from app import updatecheck as u


def test_newer_commit_means_update():
    assert u.compare(1000, {"time": 5000}) is True


def test_same_or_older_means_no_update():
    assert u.compare(5000, {"time": 5000}) is False
    assert u.compare(5000, {"time": 100}) is False


def test_unknown_means_no_update():
    assert u.compare(None, {"time": 5000}) is False
    assert u.compare(1000, None) is False


def test_check_survives_github_being_down(monkeypatch, tmp_path):
    f = tmp_path / "b"; f.write_text("1000")
    monkeypatch.setattr(u, "BUILT_AT_FILE", str(f))
    u._cache.update(at=0.0, data=None)
    def boom(): raise RuntimeError("offline")
    r = u.check(fetch=boom)
    assert r["available"] is False and r["reachable"] is False and r["built_at"] == 1000


def test_version_from_registry_tags_decides_availability(monkeypatch, tmp_path):
    f = tmp_path / "v"; f.write_text("1.5.14|abc|9")
    monkeypatch.setattr(u, "VERSION_FILE", str(f))
    u._cache.update(at=0.0, data=None, reg=None)
    r = u.check(fetch=lambda: {"sha": "x", "full": "x" * 40, "message": "m", "time": 1}, registry=lambda: "1.5.15")
    assert r["available"] is True and r["latest"]["version"] == "1.5.15"
    u._cache.update(at=0.0, data=None, reg=None)
    r = u.check(fetch=lambda: {"sha": "x", "full": "x" * 40, "message": "m", "time": 1}, registry=lambda: "1.5.14")
    assert r["available"] is False          # the commit may be newer, but its image is not published yet
    assert u.parse_version("1.5") is None and u.parse_version("1.5.2") == (1, 5, 2)
