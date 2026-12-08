"""Where the artist page draws the line between singles, EPs and albums. The web and phone apps read the same values."""
from . import db

DEFAULTS = {"single_max": 3, "ep_max": 6, "ep_title": True}
LIMIT = 30


def get(conn) -> dict:
    return {**DEFAULTS, **db.get_setting(conn, "releases", {})}


def save(conn, single_max: int, ep_max: int, ep_title: bool) -> dict:
    """ep_max equal to single_max means no EPs by song count; it can never be lower."""
    single = max(0, min(LIMIT, single_max))
    value = {"single_max": single, "ep_max": max(single, min(LIMIT, ep_max)), "ep_title": bool(ep_title)}
    db.set_setting(conn, "releases", value)
    return value
