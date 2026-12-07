import json
import urllib.error

import pytest

from app import activity, db, mix


class FakeResp:
    def __init__(self, lines, ctype="text/event-stream"):
        self._lines, self.headers = lines, {"Content-Type": ctype}

    def __iter__(self):
        return iter(self._lines)

    def read(self):
        return b"".join(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def sse(*events):
    return [(b"data: " + json.dumps(e).encode() + b"\n\n") for e in events] + [b"data: [DONE]\n\n"]


def delta(text=None, think=None):
    d = {}
    if text is not None:
        d["content"] = text
    if think is not None:
        d["reasoning_content"] = think
    return {"choices": [{"delta": d}]}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    activity._cur, activity._last = None, None


def test_streamed_reply_is_joined_and_counted(monkeypatch):
    events = sse(delta(think="hm"), delta(think="ok"), delta("{"), delta('"ids"'), delta(":[1]}"),
                 {"choices": [], "usage": {"prompt_tokens": 500, "completion_tokens": 5}})
    monkeypatch.setattr(mix.urllib.request, "urlopen", lambda req, timeout=0: FakeResp(events))
    activity.start("Daily Mix", "http://pc/v1", "m")
    out = mix.call_model("http://pc/v1", "", "m", [], track=True)
    assert out == '{"ids":[1]}'
    activity.finish(True)
    last = activity.snapshot()["last"]
    assert last["prompt_tokens"] == 500 and last["out_tokens"] == 5 and last["think_tokens"] == 2 and last["ok"] is True


def test_live_snapshot_reports_phase_and_counts():
    activity.start("AI playlist", "http://pc/v1", "m", "x")
    activity.call_begin()
    s = activity.snapshot()
    assert s["active"] and s["live"]["phase"].startswith("waiting")
    activity.chunk("think")
    assert activity.snapshot()["live"]["phase"] == "thinking"
    activity.chunk("content"); activity.chunk("content")
    live = activity.snapshot()["live"]
    assert live["phase"] == "writing the answer" and live["out_tokens"] == 3 and live["think_tokens"] == 1


def test_finish_survives_restart_and_is_idempotent():
    activity.start("Daily Mix", "s", "m")
    activity.finish(False, "boom", picked=3, wanted=50)
    activity.finish(True)                        # nothing running: ignored
    activity._last = None                        # as after a restart
    last = activity.snapshot()["last"]
    assert last["error"] == "boom" and last["picked"] == 3 and last["ok"] is False


def test_request_that_dies_half_way_still_counts_tokens(monkeypatch):
    class Dying(FakeResp):
        def __iter__(self):
            yield b"data: " + json.dumps(delta("a")).encode() + b"\n\n"
            raise OSError("connection reset")
    monkeypatch.setattr(mix.urllib.request, "urlopen", lambda req, timeout=0: Dying([]))
    activity.start("Daily Mix", "s", "m")
    with pytest.raises(OSError):
        mix.call_model("http://pc/v1", "", "m", [], track=True)
    activity.finish(False, "reset")
    assert activity.snapshot()["last"]["out_tokens"] == 1


def test_server_that_ignores_streaming_still_works(monkeypatch):
    body = json.dumps({"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 9, "completion_tokens": 2}}).encode()
    monkeypatch.setattr(mix.urllib.request, "urlopen", lambda req, timeout=0: FakeResp([body], "application/json"))
    activity.start("Daily Mix", "s", "m")
    assert mix.call_model("http://pc/v1", "", "m", [], track=True) == "hi"
    activity.finish(True)
    assert activity.snapshot()["last"]["out_tokens"] == 2


def test_retries_without_stream_options_when_server_rejects_it(monkeypatch):
    seen = []
    def fake(req, timeout=0):
        seen.append(json.loads(req.data))
        if len(seen) == 1:
            raise urllib.error.HTTPError("u", 400, "bad", {}, None)
        return FakeResp(sse(delta("ok")))
    monkeypatch.setattr(mix.urllib.request, "urlopen", fake)
    activity.start("Daily Mix", "s", "m")
    assert mix.call_model("http://pc/v1", "", "m", [], track=True) == "ok"
    assert "stream_options" in seen[0] and "stream_options" not in seen[1]
    activity.finish(True)


def test_error_event_in_stream_raises(monkeypatch):
    monkeypatch.setattr(mix.urllib.request, "urlopen", lambda req, timeout=0: FakeResp(sse({"error": {"message": "model unloaded"}})))
    activity.start("Daily Mix", "s", "m")
    with pytest.raises(RuntimeError, match="model unloaded"):
        mix.call_model("http://pc/v1", "", "m", [], track=True)
    activity.finish(False)


def test_plain_call_unchanged(monkeypatch):
    body = json.dumps({"choices": [{"message": {"content": "plain"}}]}).encode()
    monkeypatch.setattr(mix.urllib.request, "urlopen", lambda req, timeout=0: FakeResp([body], "application/json"))
    assert mix.call_model("http://pc/v1", "", "m", []) == "plain"
