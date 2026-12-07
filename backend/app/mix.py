"""Daily Mix: build a candidate pool from the library and listening history, ask the model to
pick and order the tracks, validate the reply, and fall back to yesterday's mix if it fails.

Pure functions (build_pool, parse_ids, validate) are unit tested. Network and database code
is at the bottom. See spec 5.4, 7.4 and 7.6 and the LLM addendum.
"""
import json
import os
import random
import re
import urllib.error
import urllib.request

from .ranking import Grade, Tier, TrackHistory, rank

STYLE_FAMILIAR_SHARE = {"familiar": 0.8, "balanced": 0.5, "exploratory": 0.2}
DEFAULT_STYLE = "balanced"
DEFAULT_LENGTH = 50
POOL_FACTOR = 3          # candidates sent to the model per track wanted
POOL_MAX = 150           # keeps the prompt inside a small (4096 token) context window
MIN_VALID_FRACTION = 0.7  # fewer valid ids than this share of the length = generation failed
EXPLORE_MAX_PLAYS = 2     # "rarely or never played"


def build_pool(tracks, stats, style, length, rng=None):
    """Pick the candidates sent to the model.

    tracks: list of dicts with id, title, artist, album.
    stats: {track_id: {"grades": [Grade...], "like": bool, "never": bool, "flag": str|None}}
    Returns a list of dicts: the track plus "bucket" (familiar | new) and "tier".
    """
    rng = rng or random.Random()
    share = STYLE_FAMILIAR_SHARE.get(style, STYLE_FAMILIAR_SHARE[DEFAULT_STYLE])
    total = min(max(length * POOL_FACTOR, length), POOL_MAX)
    want_fam = round(total * share)
    want_new = total - want_fam

    loved, liked, fresh, filler = [], [], [], []
    for t in tracks:
        s = stats.get(t["id"], {})
        if s.get("never") or s.get("flag") in ("removal", "broken"):
            continue
        grades = s.get("grades", [])
        tier = rank(TrackHistory(grades, bool(s.get("like")), False))
        if tier == Tier.AVOID:
            continue
        item = dict(t, tier=tier.value)
        if tier == Tier.LOVED:
            loved.append(item)
        elif tier == Tier.LIKED:
            liked.append(item)
        elif tier == Tier.SKIPPED:
            filler.append(item)           # down-weighted: only used if nothing else is left
        elif len(grades) <= EXPLORE_MAX_PLAYS:
            fresh.append(item)
        else:
            filler.append(item)
    for lst in (loved, liked, fresh, filler):
        rng.shuffle(lst)

    # loved songs are favoured: take them first, then liked ones
    fam_pick = (loved + liked)[:want_fam]
    new_pick = fresh[:want_new]
    # fill any shortfall from the other buckets so a cold start still gets a full pool
    chosen = {t["id"] for t in fam_pick + new_pick}
    for source in (fresh, loved + liked, filler):
        if len(chosen) >= total:
            break
        for t in source:
            if t["id"] not in chosen:
                chosen.add(t["id"])
                (fam_pick if t["tier"] in ("loved", "liked") else new_pick).append(t)
                if len(chosen) >= total:
                    break
    out = [dict(t, bucket="familiar") for t in fam_pick] + [dict(t, bucket="new") for t in new_pick]
    rng.shuffle(out)
    return out


def _clip(s, n):
    s = (s or "?").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def build_messages(pool, length, style, model=""):
    """Short numbered lines (1, 2, 3 ...) so the prompt stays small and the model cannot invent ids."""
    share = round(STYLE_FAMILIAR_SHARE.get(style, 0.5) * 100)
    lines = "\n".join(
        f'{i}|{_clip(t.get("artist"), 24)} - {_clip(t["title"], 36)} [{"f" if t["bucket"] == "familiar" else "n"}]'
        for i, t in enumerate(pool, 1))
    system = (
        f"You build a daily music mix. Each line is: number|artist - title [f or n]. f = familiar, n = new. "
        f"Choose exactly {length} tracks and order them for a good listening flow: vary the artists, never put "
        f"the same artist back to back, shape the energy. About {share}% should be f and the rest n. "
        'Use only the numbers shown. Reply with ONLY JSON like {"ids":[12,5,88]} and nothing else.'
    )
    if "qwen3" in (model or "").lower():
        system += " /no_think"
    return [{"role": "system", "content": system}, {"role": "user", "content": lines}]


def parse_ids(text):
    """Pull the id list out of the model's reply (tolerates think tags and code fences)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except Exception:
        return []
    ids = data.get("ids") if isinstance(data, dict) else None
    return [str(i) for i in ids] if isinstance(ids, list) else []


def validate(ids, pool, length):
    """Keep only ids from the pool, no repeats, in order. Returns None if too few are valid."""
    valid_ids = {t["id"] for t in pool}
    seen, kept = set(), []
    for i in ids:
        if i in valid_ids and i not in seen:
            seen.add(i)
            kept.append(i)
    kept = kept[:length]
    need = max(1, int(length * MIN_VALID_FRACTION))
    return kept if len(kept) >= min(need, len(pool)) else None


def call_model(base_url, api_key, model, messages, timeout=600, max_tokens=None, no_think=False, track=False):
    """One chat completion on any OpenAI-compatible endpoint (Ollama, LM Studio, Hermes Agent, ...).

    max_tokens caps the reply length (a list of numbers needs few). no_think asks reasoning models to skip their long
    "thinking" phase, which is what makes a small model look stuck. track=True streams the reply so the web app can
    show tokens and tokens per second while it is being written (see activity.py)."""
    payload = {"model": model, "messages": messages, "temperature": 0.7, "stream": False}
    if max_tokens:
        payload["max_tokens"] = max_tokens
    if no_think:
        payload["reasoning_effort"] = "none"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    url = base_url.rstrip("/") + "/chat/completions"
    if track:
        return _call_streaming(url, headers, payload, timeout)
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    return data["choices"][0]["message"]["content"]


def _open(url, headers, payload, timeout):
    return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers), timeout=timeout)


def _call_streaming(url, headers, payload, timeout):
    from . import activity
    payload = dict(payload, stream=True, stream_options={"include_usage": True})
    usage = {}
    activity.call_begin()
    try:
        try:
            r = _open(url, headers, payload, timeout)
        except urllib.error.HTTPError as e:
            if e.code not in (400, 422):
                raise
            payload.pop("stream_options")       # a server that does not know this option
            r = _open(url, headers, payload, timeout)
        with r:
            if "event-stream" not in (r.headers.get("Content-Type") or ""):     # a server that ignored stream=true
                data = json.loads(r.read().decode("utf-8", "replace"))
                usage = data.get("usage") or {}
                return data["choices"][0]["message"]["content"]
            parts = []
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if body == "[DONE]":
                    break
                try:
                    d = json.loads(body)
                except ValueError:
                    continue
                if d.get("error"):
                    raise RuntimeError(str(d["error"])[:300])
                if d.get("usage"):
                    usage = d["usage"]
                choices = d.get("choices") or []
                delta = (choices[0].get("delta") or {}) if choices else {}
                if delta.get("content"):
                    parts.append(delta["content"])
                    activity.chunk("content")
                elif delta.get("reasoning_content") or delta.get("reasoning"):
                    activity.chunk("think")
            return "".join(parts)
    finally:
        activity.call_end(usage.get("prompt_tokens"), usage.get("completion_tokens"))


def llm_models(base_url, api_key, timeout=8):
    """Ask an OpenAI-compatible server which models it offers. Raises if it cannot be reached."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    with urllib.request.urlopen(urllib.request.Request(base_url.rstrip("/") + "/models", headers=headers), timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    items = data.get("data") if isinstance(data, dict) else data
    return sorted({str(m.get("id")) for m in (items or []) if isinstance(m, dict) and m.get("id")})[:500]


def llm_reachable(base_url, api_key, timeout=8):
    if not base_url:
        return False
    try:
        llm_models(base_url, api_key, timeout)
        return True
    except Exception:
        return False
