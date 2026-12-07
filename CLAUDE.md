# Prex: rules for working in this repo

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
- Add tests with a fake `staged._ask` (see tests/test_staged.py, tests/test_promptmix.py, tests/test_mix.py).

## Releases

VERSION holds MAJOR.MINOR; the build adds the patch (commits since VERSION last changed). Add one line per version to
CHANGELOG.md. Run only the relevant tests locally with TZ=UTC; GitHub runs the full suite.
