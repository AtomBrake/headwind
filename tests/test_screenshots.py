"""The pictures of the docs: each shot of scripts/screenshots.py has its picture, and docs/SCREENSHOTS.md shows each one and counts them."""
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import screenshots  # noqa: E402

pytestmark = pytest.mark.guard
NAMES = [s[0] for s in screenshots.SHOTS]


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding='utf-8') as f:
        return f.read()


def test_each_shot_has_one_picture_and_each_picture_a_shot():
    have = [f[:-4] for f in os.listdir(os.path.join(ROOT, 'docs', 'screenshots')) if f.endswith('.jpg')]
    assert len(NAMES) == len(set(NAMES))
    assert sorted(NAMES) == sorted(have)


def test_the_page_of_all_screens_shows_each_one():
    page = _read('docs', 'SCREENSHOTS.md')
    assert sorted(re.findall(r'screenshots/([\w-]+)\.jpg', page)) == sorted(NAMES)
    assert f'All {len(NAMES)} screens' in page
    for group in page.split('<details>')[1:]:
        assert int(re.search(r'\((\d+) screens\)', group)[1]) == group.count('<img '), group[:80]
