"""Shared test helpers: fixture loading and an offline stand-in for the PlayNow API.

The fixture draw is #1297 (Dec 18, 2026):
    main 03-05-08-15-31-33-35, bonus 47, EXTRA 11-22-60-74,
    12 MAXMILLIONS sets (set 1 = 02-21-31-32-41-44-48), 75 MAXPLUS sets.
"""

import json
import os

import lottomax_check as lc

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(TESTS_DIR, "fixtures")
GOLDEN = os.path.join(TESTS_DIR, "golden")
DRAW_DATE = "2026-12-18"


def fixture_path(name):
    return os.path.join(FIXTURES, name)


def load_json(name):
    with open(fixture_path(name), encoding="utf-8") as f:
        return json.load(f)


def load_draw():
    return load_json("draw.json")


def fake_fetch_json(url):
    """Serve the fixture draw for its own date; every other date has no draw."""
    if url == lc.API_URL.format(date=DRAW_DATE):
        return load_draw()
    raise lc.DrawNotFound(url)
