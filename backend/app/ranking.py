"""Skip grading, end-of-track handling and auto ranking.

Pure Python with no dependencies, so it can be tested anywhere.
See the project spec, sections 5.3 and 5.8.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from statistics import median

EARLY_SKIP_S = 30          # skip before this = strong negative
MILD_SKIP_FRACTION = 0.5   # skip before this fraction = mild negative
END_ZONE_S = 20            # end zone: last 20 s ...
END_ZONE_FRACTION = 0.15   # ... or last 15 %, whichever is longer
OUTRO_TOLERANCE_S = 5      # skips this close together count as "same point"
MIN_PLAYS_FOR_OUTRO = 3
MIN_PLAYS_FOR_TIER = 3
MIN_PLAYS_FOR_LOVED = 8
PRIOR_PLAYS = 2            # neutral plays assumed before any history


class Grade(Enum):
    FINISHED = "finished"
    NEUTRAL = "neutral"
    MILD = "mild_negative"
    STRONG = "strong_negative"


class Tier(Enum):
    LOVED = "loved"
    LIKED = "liked"
    NEUTRAL = "neutral"
    SKIPPED = "skipped"
    AVOID = "avoid"


GRADE_WEIGHT = {
    Grade.FINISHED: 1.0,
    Grade.NEUTRAL: 0.25,
    Grade.MILD: -0.75,
    Grade.STRONG: -1.0,
}

DEFAULT_EMOJIS = {
    Tier.LOVED: "😍",
    Tier.LIKED: "🙂",
    Tier.NEUTRAL: "😐",
    Tier.SKIPPED: "🙁",
    Tier.AVOID: "🚫",
}


def end_zone_start(length_s: float) -> float:
    """Second at which the end-of-track zone begins."""
    return length_s - max(END_ZONE_S, length_s * END_ZONE_FRACTION)


def grade_play(listened_s: float, length_s: float, finished: bool,
               outro_s: float | None = None) -> Grade:
    """Grade one play.

    A skip in the end zone, or at/after the track's learned outro point,
    counts as finished so a skit at the end never counts against a song.
    """
    if finished:
        return Grade.FINISHED
    if listened_s >= end_zone_start(length_s):
        return Grade.FINISHED
    if outro_s is not None and listened_s >= outro_s - OUTRO_TOLERANCE_S:
        return Grade.FINISHED
    if listened_s < EARLY_SKIP_S:
        return Grade.STRONG
    if listened_s < length_s * MILD_SKIP_FRACTION:
        return Grade.MILD
    return Grade.NEUTRAL


def learn_outro(skip_points_s: list[float], total_plays: int,
                length_s: float) -> float | None:
    """Return a learned outro point, or None.

    skip_points_s: where the user skipped, in recent plays that ended in a skip.
    The point is learned when most recent plays were skipped at about the
    same late point in the track.
    """
    if total_plays < MIN_PLAYS_FOR_OUTRO or len(skip_points_s) < MIN_PLAYS_FOR_OUTRO:
        return None
    mid = median(skip_points_s)
    if mid < length_s * 0.6:
        return None
    close = [p for p in skip_points_s if abs(p - mid) <= OUTRO_TOLERANCE_S]
    if len(close) / total_plays < 0.6:
        return None
    return float(median(close))


@dataclass
class TrackHistory:
    grades: list[Grade]
    really_like: bool = False
    never_play: bool = False


def rank(history: TrackHistory) -> Tier:
    """Rank a track using plays as well as skips."""
    if history.never_play:
        return Tier.AVOID
    n = len(history.grades)
    total = sum(GRADE_WEIGHT[g] for g in history.grades)
    if history.really_like:
        total += 2.0
        n += 2
    if n < MIN_PLAYS_FOR_TIER and not history.really_like:
        return Tier.NEUTRAL
    avg = total / (n + PRIOR_PLAYS)
    if avg >= 0.55 and n >= MIN_PLAYS_FOR_LOVED:
        return Tier.LOVED
    if avg >= 0.25:
        return Tier.LIKED
    if avg > -0.15:
        return Tier.NEUTRAL
    if avg > -0.45:
        return Tier.SKIPPED
    return Tier.AVOID


def rank_group(histories: list[TrackHistory]) -> Tier:
    """Rank an album or artist from the combined history of its tracks."""
    combined = TrackHistory(grades=[g for h in histories for g in h.grades])
    return rank(combined)
