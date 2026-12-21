"""Prex backend: builds the FastAPI app from the feature modules in app/routes/ and serves the web app.

Each file in app/routes/ holds one feature's endpoints (and the helpers only it uses). Helpers several features
share live in app/common.py. To add an endpoint, put it in the matching routes file; a new feature gets a new file
there and one line in ROUTERS below.
"""
import os

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from .routes import (audio, cleanup, edit, explicit, files, flags, folders, library, merge, mix, playback, rename,
                     system, tags, ytm)

app = FastAPI(title="Prex backend")
app.add_middleware(GZipMiddleware, minimum_size=1000)

ROUTERS = (playback, system, library, ytm, explicit, cleanup, tags, files, mix, flags, audio, edit, rename, folders,
           merge)
for _m in ROUTERS:
    app.include_router(_m.router)


@app.get("/", include_in_schema=False)
def web_root():
    return RedirectResponse("/web/", status_code=307)


# --- web app (mounted last so it never shadows an API route) ---
_WEB_DIR = os.path.join(os.path.dirname(__file__), "web")


class _FreshStatic(StaticFiles):
    """The web files are re-checked on every load, so a redeploy shows up without a hard refresh."""
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


if os.path.isdir(_WEB_DIR):
    app.mount("/web", _FreshStatic(directory=_WEB_DIR, html=True), name="web")
