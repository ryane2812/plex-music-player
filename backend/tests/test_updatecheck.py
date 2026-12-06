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
