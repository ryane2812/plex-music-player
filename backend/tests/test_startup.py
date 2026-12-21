"""The server starts every background job once, in order, through main.lifespan."""
from fastapi.testclient import TestClient

from app import main


def test_startup_runs_every_job_once_in_order(monkeypatch):
    calls = []
    expected = [f.__name__ for f in main.STARTUP]
    fakes = []
    for i, fn in enumerate(main.STARTUP):
        if i % 2:
            async def fake(name=fn.__name__):
                calls.append(name)
        else:
            def fake(name=fn.__name__):
                calls.append(name)
        fakes.append(fake)
    monkeypatch.setattr(main, "STARTUP", tuple(fakes))   # half plain functions, half async, like the real ones
    with TestClient(main.app):
        pass
    assert calls == expected
    assert len(calls) == 9


def test_no_old_style_startup_hooks():
    import glob
    import os
    here = os.path.dirname(__file__)
    for f in glob.glob(os.path.join(here, "..", "app", "**", "*.py"), recursive=True):
        assert "on_event(" not in open(f).read(), f
