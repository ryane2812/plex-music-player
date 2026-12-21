# Prex: rules for working in this repo

## Where backend code goes

- `backend/app/main.py` only builds the app: it includes the routers from `app/routes/` and serves the web app. Do not
  add endpoints there.
- `backend/app/routes/<feature>.py` holds one feature's endpoints and the helpers only that feature uses (playback,
  library, mix, ytm, tags, rename, merge, ...). Put a new endpoint in the matching file; a new feature gets a new file
  plus one entry in `ROUTERS` in main.py.
- `backend/app/common.py` holds the few helpers every feature uses (`auth`, `auth_or_query`, `now`, `_plex`,
  `_track_file`, `_rescan`).
- The logic itself (ranking, radio, staged picking, tag writing, ...) stays in the plain modules in `backend/app/`.
  Inside a routes file, those are imported with two dots (`from .. import radio`), including imports inside functions.

## AI-made lists use the staged engine (backend/app/staged.py)

Every feature that asks the local model to choose songs (AI playlist, Daily Mix, and anything added later: radio from a
seed, forgotten favourites, replacement-version picks, new-music feed) must go through `staged.pick_list()`. Never send
the model one big prompt over the whole library or a pool of a few hundred songs.

- Choose in stages: artists, then albums, then songs, each cut into chunks of a few dozen lines.
- Songs that are always candidates (named artists, loved songs) are the `focus` list; the rest go in `others` (artist -> songs).
- A bad or empty reply for one chunk is filled from the best-liked items, never a failure. Only an unreachable model, or
  every reply being unusable, is an error (the caller then does its own fallback, e.g. yesterday's mix).
- Thinking models (Nemotron, Qwen3) are told to skip thinking and get 2,400 reply tokens so a long think cannot eat the answer.
- Report progress with the `progress(step, text, sub)` callback and show it on the page.
- Features that never call the model (Shuffle library, which must stay fully random) are not affected.
- Features where the model only reads a request or labels songs, and never chooses them, are not affected either:
  AI search (airadio.py) asks the model for a small recipe and Prex fills the radio itself; mood tagging (moods.py) labels
  songs a few dozen at a time. Keep those prompts small and validate every reply.
- Add tests with a fake `staged._ask` (see tests/test_staged.py, tests/test_promptmix.py, tests/test_mix.py).

## Design language (web and Android)

Every icon and button, including in future features, uses the Prex set. Never use emoji or text symbols (▶ ✕ 🗑 ★ ⋮) as icons.

- Icons come from `backend/app/web/js/icons.js` (web) and `Icons.kt` (Android). Add a new drawing to both, with the same
  path: rounded lines in a 24x24 box, painted in the colour gradient on a dark tile with a gradient edge.
- Switched on (liked, never again, current tab) fills the tile with the gradient. Delete is red.
- Main buttons are a gradient pill with dark ink. Buttons with an icon have a gradient edge.
- Never hardcode the accent or background: use `--accent`, `--accent2`, `--grad`, `--surface`, `--chrome` (web) and
  `LocalGradient`, `LocalAccent`, `MaterialTheme.colorScheme` (Android). Colour and background are picked separately
  in Settings > Appearance, so everything must work with any pair.
- The one exception is Android Auto, which can only show text, so song titles there use the ranking emojis.

## Releases

VERSION holds MAJOR.MINOR; the build adds the patch (commits since VERSION last changed). Add one line per version to
CHANGELOG.md. Run only the relevant tests locally with TZ=UTC; GitHub runs the full suite.
