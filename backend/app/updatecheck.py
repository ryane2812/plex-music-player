"""Is there a newer version of this server on GitHub than the one running?

The server is rebuilt from GitHub in Dockge. The image records when it was built (BUILT_AT_FILE,
written by the Dockerfile); GitHub says when the backend folder last changed. If GitHub is newer,
an update is waiting. Nothing here changes anything: the web app just shows a banner.
"""
import os
import time
from datetime import datetime

import requests

BUILT_AT_FILE = os.environ.get("BUILT_AT_FILE", "/srv/built_at")
REPO = os.environ.get("UPDATE_REPO", "ryane2812/plex-music-player")
URL = f"https://api.github.com/repos/{REPO}/commits"
_cache: dict = {"at": 0.0, "data": None}
TTL = 600


VERSION_FILE = os.environ.get("VERSION_FILE", "/srv/version")


def version() -> dict:
    """This server's build number and commit, written into the image when it is built."""
    try:
        parts = open(VERSION_FILE).read().strip().split("|")
        return {"version": parts[0] or "dev", "sha": (parts[1] if len(parts) > 1 else "")[:7], "build": parts[2] if len(parts) > 2 else ""}
    except Exception:
        return {"version": "dev", "sha": "", "build": ""}


def built_at() -> int | None:
    try:
        return int(open(BUILT_AT_FILE).read().strip())
    except Exception:
        return None


def _latest():
    r = requests.get(URL, params={"path": "backend", "per_page": 1}, timeout=6,
                     headers={"Accept": "application/vnd.github+json"})
    r.raise_for_status()
    c = r.json()[0]
    when = datetime.fromisoformat(c["commit"]["committer"]["date"].replace("Z", "+00:00")).timestamp()
    return {"sha": c["sha"][:7], "message": c["commit"]["message"].splitlines()[0], "time": int(when), "version": _latest_version(c["sha"])}


def _latest_version(head_sha) -> str | None:
    """The version number GitHub's newest build will have: MAJOR.MINOR from the VERSION file plus the commits since it changed,
    the same sum the build does. None if GitHub will not say."""
    try:
        h = {"Accept": "application/vnd.github+json"}
        base = requests.get(f"https://api.github.com/repos/{REPO}/commits", params={"path": "VERSION", "per_page": 1}, timeout=6, headers=h).json()[0]["sha"]
        ahead = requests.get(f"https://api.github.com/repos/{REPO}/compare/{base}...{head_sha}", timeout=6, headers=h).json()["ahead_by"]
        mm = requests.get(f"https://api.github.com/repos/{REPO}/contents/VERSION", params={"ref": head_sha}, timeout=6,
                          headers={"Accept": "application/vnd.github.raw+json"}).text.strip()
        return f"{mm}.{ahead}"
    except Exception:  # noqa: BLE001
        return None


def compare(built: int | None, latest: dict | None) -> bool:
    """True when GitHub has a backend change newer than this build. Unknown on either side means no."""
    return bool(built and latest and latest["time"] > built + 60)


def check(fetch=_latest, now=time.time):
    """Cached for ten minutes so the web app can ask often without hitting GitHub."""
    b = built_at()
    if _cache["data"] is None or now() - _cache["at"] > TTL:
        try:
            _cache["data"] = fetch()
        except Exception:
            _cache["data"] = _cache["data"]  # keep the last answer if GitHub cannot be reached
        _cache["at"] = now()
    latest = _cache["data"]
    return {"version": version(), "built_at": b, "available": compare(b, latest),
            "latest": latest, "reachable": latest is not None, "can_apply": apply_enabled()}


def apply_enabled() -> bool:
    return bool(os.environ.get("WATCHTOWER_URL") and os.environ.get("WATCHTOWER_TOKEN"))


def apply() -> bool:
    """Ask Watchtower to look for a new image now. It restarts this server if there is one, so the reply may never
    arrive: that is fine, the web app just waits for the server to come back."""
    if not apply_enabled():
        return False
    try:
        requests.post(os.environ["WATCHTOWER_URL"].rstrip("/") + "/v1/update", timeout=5,
                      headers={"Authorization": "Bearer " + os.environ["WATCHTOWER_TOKEN"]})
    except Exception:
        pass
    return True
