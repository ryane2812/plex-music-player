"""AI help for duplicate groups that need a look: is it the same recording twice, or different versions (live, remix,
extended, remaster, a different mix)? For the same recording it suggests the copy to keep, with a one-line reason.

Only suggestions: the Duplicates page shows them and nothing is trashed until you press a button. Explicit copies
always win (an explicit mark in the file, or Prex hearing which copy is clean): the model may not pick around them.
Groups go to the model a few at a time. The pure helpers (build_prompt, parse_reply, enforce) are unit tested.
"""
import json
import re
import threading

CHUNK = 6

SYSTEM = (
    "You sort out duplicate songs in a music library. Each group is copies of the same artist and title. Decide if "
    "the copies are the same recording (same song on an album and a single, a deluxe edition, a compilation, or a "
    "re-download) or different versions (live, remix, extended, radio edit, acoustic, instrumental, a re-recording or "
    "clearly different length). For the same recording, pick the copy to keep: the one on the main album beats a "
    "single, EP or compilation unless its quality is clearly worse; more plays is a small plus. If a group says "
    "'must keep one of', the keep must be one of those ids. "
    'Reply with only JSON: {"groups": [{"group": "g1", "verdict": "same" or "different", "keep": "<copy id or null>", '
    '"sure": "high" or "low", "reason": "one short sentence"}]}. One entry per group, in the same order.')


def _fmt_copy(it):
    bits = [f"id {it['id']}", f"album \"{it.get('album') or '?'}\"" + (f" ({it['release']})" if it.get("release") else ""),
            f"track {it.get('number') or '?'}", f"{int(it.get('duration_s') or 0) // 60}:{int(it.get('duration_s') or 0) % 60:02d}",
            f"{(it.get('codec') or '').upper()} {it.get('bitrate') or '?'} kbps", f"{it.get('plays', 0)} plays"]
    if it.get("explicit") or it.get("guess") == "explicit":
        bits.append("explicit")
    if it.get("clean") or it.get("guess") == "clean":
        bits.append("clean")
    return "  - " + ", ".join(bits) + f"\n    file: {it.get('path') or ''}"


def allowed_keeps(group):
    """Ids the keep must come from: the explicit copies when any copy is known or heard to be explicit, else all."""
    ex = [i["id"] for i in group["items"] if i.get("explicit") or i.get("guess") == "explicit"]
    return ex or [i["id"] for i in group["items"]]


def build_prompt(groups):
    """groups: Duplicates-page groups (items with id, album, release, ...). Labelled g1, g2, ... in order."""
    parts = []
    for n, g in enumerate(groups, 1):
        first = g["items"][0]
        lines = [f"g{n}: {first.get('artist') or '?'} - {first.get('title') or '?'}"] + [_fmt_copy(i) for i in g["items"]]
        must = allowed_keeps(g)
        if len(must) < len(g["items"]):
            lines.append("  must keep one of: " + ", ".join(must) + " (the explicit copies)")
        parts.append("\n".join(lines))
    return "Duplicate groups:\n\n" + "\n\n".join(parts)


def _json_block(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    cut = m.group(0)
    try:
        return json.loads(cut)
    except ValueError:
        i = cut.rfind("}")
        while i > 0:        # a cut-off reply: keep the groups that are complete
            try:
                return json.loads(cut[:i + 1] + "]}")
            except ValueError:
                i = cut.rfind("}", 0, i)
        return None


def parse_reply(text, groups):
    """{group_key: {verdict, keep, sure, reason}} for these groups. Unknown labels and bad ids are dropped."""
    data = _json_block(text)
    rows = data.get("groups") if isinstance(data, dict) else data if isinstance(data, list) else None
    out = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        m = re.fullmatch(r"g?(\d+)", str(r.get("group", "")).strip().lower())
        if not m or not (1 <= int(m.group(1)) <= len(groups)):
            continue
        g = groups[int(m.group(1)) - 1]
        verdict = "different" if str(r.get("verdict", "")).lower().startswith("diff") else "same"
        keep = str(r.get("keep") or "").strip() or None
        out[g["key"]] = enforce(g, {"verdict": verdict, "keep": keep,
                                    "sure": "high" if str(r.get("sure", "")).lower() == "high" else "low",
                                    "reason": re.sub(r"\s+", " ", str(r.get("reason") or "")).strip()[:200]})
    return out


def enforce(group, ans):
    """The keep must be a copy in the group and, when an explicit copy exists, an explicit one."""
    ans = dict(ans)
    if ans["verdict"] == "different":
        ans["keep"] = None
    elif ans["keep"] not in allowed_keeps(group):
        ans["keep"] = None
    return ans


# ---- background job over the groups that need a look ----

STATE = {"running": False, "done": 0, "total": 0, "error": "", "stop": False}
_lock = threading.Lock()


def status():
    return {k: v for k, v in STATE.items() if k != "stop"}


def stop():
    STATE["stop"] = True


def start(groups, ask, save):
    """ask(text) -> reply text; save(group_key, answer) stores one result."""
    with _lock:
        if STATE["running"]:
            return False
        STATE.update(running=True, done=0, total=len(groups), error="", stop=False)

    def go():
        try:
            for i in range(0, len(groups), CHUNK):
                if STATE["stop"]:
                    break
                part = groups[i:i + CHUNK]
                try:
                    got = parse_reply(ask(build_prompt(part)), part)
                    if not got:     # one more try: small models sometimes wander off the format
                        got = parse_reply(ask(build_prompt(part) + "\n\nReply with the JSON only."), part)
                except Exception as e:  # noqa: BLE001
                    STATE["error"] = str(e)[:300]
                    break
                for key, ans in got.items():
                    save(key, ans)
                STATE["done"] = min(len(groups), i + CHUNK)
        finally:
            STATE["running"] = False

    threading.Thread(target=go, daemon=True).start()
    return True
