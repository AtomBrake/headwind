"""Pages moved to the spacing and text-size classes (docs/UI.md) keep to them: no margin above or below, and no text size, in a style
attribute. Add a page here once it is converted."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard
ROOT = Path(__file__).resolve().parent.parent
CONVERTED = ['templates/activity.html', 'templates/gallery.html', 'templates/_gallery_months.html', 'templates/_training.html', 'templates/_training_load.html', 'templates/_workout_check.html', 'templates/import.html', 'templates/review.html', 'templates/deleted.html',
             'templates/goals.html', 'templates/_goal_form.html', 'templates/goal_edit.html',
             *sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / 'templates').glob('training*.html')),
             *sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / 'templates' / 'settings').glob('*.html'))]

STYLE = re.compile(r'\bstyle="([^"]*)"')
VERTICAL = re.compile(r'(?<![\w-])margin-(?:top|bottom)\s*:\s*[^;"]*\d')
SHORTHAND = re.compile(r'(?<![\w-])margin\s*:\s*([^;"]+)')
SIZE = re.compile(r'(?<![\w-])font-size\s*:\s*(\d*\.?\d+)rem')


def _by_hand(style):
    if VERTICAL.search(style):
        return True
    for value in SHORTHAND.findall(style):
        if value.split() != ['0', '0', '0', 'auto']:                        # pushed to the right: nothing above or below
            return True
    return any(0.65 <= float(size) <= 1.25 for size in SIZE.findall(style))    # an avatar's initial and a headline figure have their own


@pytest.mark.parametrize('page', CONVERTED)
def test_converted_pages_use_the_classes(page):
    text = (ROOT / page).read_text(encoding='utf-8')
    found = [s for s in STYLE.findall(text) if _by_hand(s)]
    assert not found, 'use mt-, mb-, m-0 or text- classes (docs/UI.md) instead: %s' % found


def test_the_check_sees_what_it_should():
    for style in ('margin-top:1rem;', 'color:var(--text); margin:0 0 0.75rem;', 'font-size:0.875rem;', 'font-size:.9rem', 'margin:0'):
        assert _by_hand(style), style
    for style in ('margin:0 0 0 auto;', 'margin-left:0.3rem;', 'font-size:2.25rem;', 'font-size:0.55rem;', 'display:flex; gap:0.5rem;'):
        assert not _by_hand(style), style


def test_every_class_used_is_defined():
    css = (ROOT / 'static/css/style.css').read_text(encoding='utf-8')
    defined = set(re.findall(r'\.(m[tb]?-\d|text-(?:2xs|xs|sm|md|lg|xl))\b', css))
    used = set()
    for f in ROOT.glob('templates/**/*.html'):
        for names in re.findall(r'class="([^"]*)"', f.read_text(encoding='utf-8')):
            used |= set(re.findall(r'(?<![\w-])(m[tb]?-\d+|text-\d?[a-z]{2})(?![\w-])', names))
    assert used and used <= defined, used - defined


def test_a_wide_button_has_its_text_in_the_centre():
    css = (ROOT / 'static/css/style.css').read_text(encoding='utf-8')
    rule = re.search(r'^\.btn \{([^}]*)\}', css, re.M).group(1)
    assert re.search(r'justify-content:\s*center', rule), '.btn is a flex box: without this, a button wider than its text has it at the left'
