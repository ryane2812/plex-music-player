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
    return {"sha": c["sha"][:7], "full": c["sha"], "message": c["commit"]["message"].splitlines()[0], "time": int(when)}


IMAGE = os.environ.get("UPDATE_IMAGE", REPO)


def parse_version(v):
    """'1.5.15' -> (1, 5, 15); anything else -> None."""
    try:
        p = tuple(int(x) for x in str(v).strip().split("."))
        return p if len(p) == 3 else None
    except (TypeError, ValueError):
        return None


def _registry_latest() -> str | None:
    """The newest version number published as an image tag on GitHub's container registry (no GitHub API limits apply)."""
    tok = requests.get("https://ghcr.io/token", params={"scope": f"repository:{IMAGE}:pull"}, timeout=6).json()["token"]
    url, best = f"https://ghcr.io/v2/{IMAGE}/tags/list?n=1000", None
    for _ in range(6):
        r = requests.get(url, headers={"Authorization": f"Bearer {tok}"}, timeout=6)
        r.raise_for_status()
        for t in r.json().get("tags") or []:
            v = parse_version(t)
            if v and (best is None or v > best):
                best = v
        nxt = r.links.get("next", {}).get("url")
        if not nxt:
            break
        url = nxt if nxt.startswith("http") else "https://ghcr.io" + nxt
    return ".".join(map(str, best)) if best else None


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


def check(fetch=_latest, now=time.time, registry=_registry_latest):
    """Cached for ten minutes so the web app can ask often without hitting GitHub."""
    b = built_at()
    if _cache["data"] is None or now() - _cache["at"] > TTL:
        try:
            _cache["data"] = fetch()
        except Exception:
            _cache["data"] = _cache["data"]  # keep the last answer if GitHub cannot be reached
        try:
            _cache["reg"] = registry()
        except Exception:
            _cache["reg"] = None
        _cache["at"] = now()
    latest = dict(_cache["data"]) if _cache["data"] else None
    reg = _cache.get("reg")
    running = version()
    if latest is not None:
        ver = reg
        if not ver and latest.get("full"):
            ver = _latest_version(latest["full"])     # fall back to counting commits with the GitHub API
        latest["version"] = ver
    have, want = parse_version(running["version"]), parse_version(reg)
    # the published image tags are the truth about what can be installed; fall back to commit times if they cannot be read
    available = (want > have) if (have and want) else compare(b, latest)
    return {"version": running, "built_at": b, "available": available,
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
