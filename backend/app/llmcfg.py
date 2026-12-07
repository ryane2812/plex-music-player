"""The model endpoint (Ollama, LM Studio, Hermes Agent, any OpenAI-compatible server).

Values saved in the app (Settings > AI model) override the defaults from Dockge's .env. They are kept in the
settings table on the server's data volume. The key is never sent back to any client and never logged.
"""
import json
import os
import time
import urllib.error
import urllib.request

from . import db, mix

FIELDS = ("base_url", "api_key", "model")
SAVED = {"base_url": "llm_base_url", "api_key": "llm_api_key", "model": "llm_model"}


def env_defaults():
    return {
        "base_url": os.environ.get("LLM_BASE_URL", "").strip(),
        "api_key": os.environ.get("LLM_API_KEY", ""),
        "model": os.environ.get("LLM_MODEL", "").strip() or "qwen3:8b",
    }


def clean_base(url):
    """Tidy a typed address. Adds /v1 when only a host and port were given (every supported server uses /v1)."""
    url = (url or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")) or not url.split("//", 1)[1].strip("/"):
        raise ValueError("The address must start with http:// or https:// and name a host, e.g. http://192.168.1.50:1234/v1")
    if "/" not in url.split("//", 1)[1]:
        url += "/v1"
    return url


def saved(conn):
    return {f: db.get_setting(conn, SAVED[f]) for f in FIELDS}


def effective(conn):
    """The values used for every model call: (base_url, api_key, model)."""
    env, sv = env_defaults(), saved(conn)
    base = sv["base_url"] or env["base_url"]
    key = sv["api_key"] if sv["api_key"] is not None else env["api_key"]   # a saved "" means "no key", on purpose
    model = sv["model"] or env["model"]
    return base, key, model


def describe(conn):
    """What the Settings page shows. Never includes the key itself."""
    env, sv = env_defaults(), saved(conn)
    base, key, model = effective(conn)
    return {
        "base_url": base, "base_url_source": "app" if sv["base_url"] else "env",
        "model": model, "model_source": "app" if sv["model"] else "env",
        "key_set": bool(key), "key_source": "app" if sv["api_key"] is not None else "env",
        "defaults": {"base_url": env["base_url"], "model": env["model"], "key_set": bool(env["api_key"])},
    }


def save(conn, base_url=None, api_key=None, model=None, reset=()):
    """None = leave alone. api_key "" = explicitly no key. reset = fields to put back to the .env default."""
    for f in reset:
        if f in SAVED:
            db.delete_setting(conn, SAVED[f])
    if base_url is not None and "base_url" not in reset:
        db.set_setting(conn, SAVED["base_url"], clean_base(base_url))
    if api_key is not None and "api_key" not in reset:
        db.set_setting(conn, SAVED["api_key"], api_key.strip())
    if model is not None and model.strip() and "model" not in reset:
        db.set_setting(conn, SAVED["model"], model.strip())


def _friendly(e):
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            return f"The server refused the key (HTTP {e.code})."
        if e.code == 404:
            return "Not found (HTTP 404). Check that the address ends in /v1."
        return f"The server answered with an error (HTTP {e.code})."
    if isinstance(e, urllib.error.URLError):
        return f"Could not connect: {e.reason}"
    if isinstance(e, TimeoutError) or "timed out" in str(e):
        return "The server did not answer in time."
    return f"{type(e).__name__}: {e}"


def list_models(base_url, api_key, timeout=6):
    """Model ids the endpoint offers, or None if it could not be asked."""
    try:
        return mix.llm_models(base_url, api_key, timeout)
    except Exception:  # noqa: BLE001
        return None


def get_models(base_url, api_key, timeout=8):
    """The "Get models" button: which models the server typed on the page offers. Needs no valid model name."""
    out = {"models": [], "error": None}
    if not base_url:
        out["error"] = "No address set."
        return out
    try:
        out["models"] = mix.llm_models(base_url, api_key, timeout)
    except Exception as e:  # noqa: BLE001
        out["error"] = _friendly(e)
        return out
    if not out["models"]:
        out["error"] = "The server answered but lists no models. Load one first."
    return out


def check(base_url, api_key, model, chat_timeout=180):
    """Test connection: is it reachable, does the model exist, and does a tiny request come back as valid JSON."""
    out = {"reachable": False, "models": [], "model_found": None, "json_ok": False, "error": None, "seconds": None}
    t0 = time.time()
    if not base_url:
        out["error"] = "No address set."
        return out
    try:
        ids = mix.llm_models(base_url, api_key, 8)
        out["reachable"], out["models"] = True, ids
        out["model_found"] = (model in ids) if ids else None
    except urllib.error.HTTPError as e:
        if e.code != 404:       # some servers have no model list; the chat request below decides
            out["error"] = _friendly(e)
            out["seconds"] = round(time.time() - t0, 1)
            return out
    except Exception as e:  # noqa: BLE001
        out["error"] = _friendly(e)
        out["seconds"] = round(time.time() - t0, 1)
        return out
    if out["model_found"] is False:
        out["error"] = f'The server does not list a model called "{model}". Pick one from the list.'
        out["seconds"] = round(time.time() - t0, 1)
        return out
    try:
        reply = mix.call_model(base_url, api_key, model, [{"role": "user", "content": 'Reply with only this JSON and nothing else: {"ok": true}'}],
                               timeout=chat_timeout, max_tokens=200, no_think="qwen3" in (model or "").lower())
        out["reachable"] = True
        a, b = reply.find("{"), reply.rfind("}")
        try:
            out["json_ok"] = a >= 0 and json.loads(reply[a:b + 1]).get("ok") is True
        except ValueError:
            out["json_ok"] = False
        if not out["json_ok"]:
            out["error"] = "The model answered, but not with valid JSON. Mixes may fail with this model."
    except Exception as e:  # noqa: BLE001
        out["error"] = _friendly(e)
    out["seconds"] = round(time.time() - t0, 1)
    return out
