"""What the model is doing right now, and what its last run looked like (tokens and tokens per second).

mix.call_model reports every streamed chunk here. Most servers send one token per chunk, so the live count is
approximate (the web page shows it with a ~). When the server reports exact usage at the end of a request, the totals
use that instead. The last finished run is saved in the settings table so it survives a restart.
"""
import threading
import time
from datetime import datetime, timezone

from . import db

_lock = threading.Lock()
_cur = None
_last = None
SAVED_KEY = "llm_last_activity"


def start(kind, server, model, detail=""):
    global _cur
    with _lock:
        _cur = {"kind": kind, "server": server, "model": model, "detail": detail, "t0": time.time(), "calls": 0, "call": None,
                "prompt_tokens": 0, "out_tokens": 0, "think_tokens": 0, "gen_s": 0.0}


def call_begin():
    with _lock:
        if _cur is not None:
            _cur["calls"] += 1
            _cur["call"] = {"t0": time.time(), "first": None, "last": None, "text": 0, "think": 0}


def chunk(kind):
    """One streamed piece of the answer ("content") or of the model's reasoning ("think")."""
    now = time.time()
    with _lock:
        c = _cur["call"] if _cur is not None else None
        if c is None:
            return
        if c["first"] is None:
            c["first"] = now
        c["last"] = now
        c["text" if kind == "content" else "think"] += 1


def call_end(prompt_tokens=None, completion_tokens=None):
    with _lock:
        c = _cur["call"] if _cur is not None else None
        if c is None:
            return
        n = c["text"] + c["think"]
        _cur["out_tokens"] += completion_tokens if completion_tokens else n
        _cur["think_tokens"] += c["think"]
        if c["first"] and c["last"]:
            _cur["gen_s"] += c["last"] - c["first"]
        if prompt_tokens:
            _cur["prompt_tokens"] += prompt_tokens
        _cur["call"] = None


def _tps(tokens, seconds):
    return round(tokens / seconds, 1) if seconds and seconds > 0 and tokens > 1 else None


def finish(ok, error=None, **extra):
    """Close the run in progress and remember it. Safe to call when nothing is running."""
    global _cur, _last
    call_end()          # a request that died half way still counts what it produced
    with _lock:
        cur, _cur = _cur, None
    if cur is None:
        return
    rec = {"kind": cur["kind"], "server": cur["server"], "model": cur["model"], "detail": cur["detail"], "ok": bool(ok),
           "error": (str(error)[:300] if error else None), "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "seconds": round(time.time() - cur["t0"], 1), "calls": cur["calls"], "prompt_tokens": cur["prompt_tokens"] or None,
           "out_tokens": cur["out_tokens"], "think_tokens": cur["think_tokens"], "tps": _tps(cur["out_tokens"], cur["gen_s"])}
    rec.update(extra)
    with _lock:
        _last = rec
    try:
        conn = db.connect()
        db.set_setting(conn, SAVED_KEY, rec)
        conn.close()
    except Exception:  # noqa: BLE001
        pass            # showing the numbers is never worth failing a mix


def snapshot():
    """For the web page: the live numbers while a request is running, plus the last finished run."""
    now = time.time()
    with _lock:
        cur, last = _cur, _last
        live = None
        if cur is not None:
            c = cur["call"]
            n = (c["text"] + c["think"]) if c else 0
            out = cur["out_tokens"] + n
            if c and c["first"] is None:
                phase = "waiting for the model (loading it or reading the prompt)"
            elif c and c["text"] == 0 and c["think"] > 0:
                phase = "thinking"
            elif c:
                phase = "writing the answer"
            else:
                phase = "between requests"
            tps = _tps(n, c["last"] - c["first"]) if c and c["first"] and c["last"] else _tps(cur["out_tokens"], cur["gen_s"])
            live = {"kind": cur["kind"], "server": cur["server"], "model": cur["model"], "detail": cur["detail"], "phase": phase,
                    "elapsed_s": round(now - cur["t0"], 1), "calls": cur["calls"], "prompt_tokens": cur["prompt_tokens"] or None,
                    "out_tokens": out, "think_tokens": cur["think_tokens"] + (c["think"] if c else 0), "tps": tps,
                    "wait_s": round(now - c["t0"], 1) if c and c["first"] is None else None}
    if last is None:
        try:
            last = db.get_setting(db.connect(), SAVED_KEY)
        except Exception:  # noqa: BLE001
            last = None
    return {"active": live is not None, "live": live, "last": last}
