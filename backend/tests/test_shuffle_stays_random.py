import os
import re


def test_shuffle_library_stays_purely_random():
    """The Shuffle library tile must stay a plain random slice of everything (a standing rule from the user)."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "app", "routes", "library.py")).read()
    body = re.search(r'def random_tracks\(.*?\n\n\n', src, re.S).group(0)
    code = body.split('"""')[-1].lower()          # the code after the docstring
    assert 'sort="random"' in code
    for banned in ("rank", "stats", "never", "grade", "heard", "flag", "mix_job"):
        assert banned not in code, banned
