"""Find 'artists' that are really messy tags (track titles, track numbers, handles).

Detection only. Nothing here writes to Plex or to files. See the library cleanup addendum.
"""
import re
from pathlib import PurePosixPath, PureWindowsPath

# "1. Intro", "03 Greedo", "04Starwars", "12 - Song", "7 MUST"
TRACK_NUMBER_PREFIX = re.compile(r"^\s*\d{1,3}\s*([.\-)_]\s*|\s+)?\S")
HANDLE_OR_URL = re.compile(r"^@|https?://|www\.|\.com\b", re.I)
JUST_NUMBER = re.compile(r"^\s*\d+\s*$")
# Real artists that legitimately start with digits (extend as needed)
ALLOW = {"50 cent", "88-keys", "311", "2pac", "21 savage", "6lack", "3oh!3", "5 seconds of summer"}


def name_reasons(name: str) -> list[str]:
    """Reasons an artist name looks like a track title or junk. Empty list = looks fine."""
    n = name.strip()
    if n.lower() in ALLOW:
        return []
    reasons = []
    if JUST_NUMBER.match(n):
        reasons.append("name is only a number")
    elif TRACK_NUMBER_PREFIX.match(n) and re.match(r"^\s*\d{1,3}\s*[.\-)_]", n):
        reasons.append("name starts with a track number")
    elif re.match(r"^\s*0\d", n):
        reasons.append("name starts with a track number")
    if HANDLE_OR_URL.search(n):
        reasons.append("name looks like a handle or web address")
    return reasons


def guess_from_path(file_path: str):
    """Guess (artist, album) from a path like /music/Artist/Album/01 - Title.mp3."""
    p = PureWindowsPath(file_path) if "\\" in file_path else PurePosixPath(file_path)
    parts = [x for x in p.parts if x not in ("/", "\\")]
    if len(parts) >= 3:
        return parts[-3], parts[-2]
    if len(parts) == 2:
        return None, parts[-2]
    return None, None


def is_suspicious(name: str, track_count: int, track_titles: list[str] | None = None) -> list[str]:
    reasons = name_reasons(name)
    if track_titles and any(name.strip().lower() == t.strip().lower() for t in track_titles):
        reasons.append("name matches one of its own track titles")
    if track_count == 1 and not reasons:
        # A lone track is only a weak hint
        reasons.append("only one track")
    return reasons
