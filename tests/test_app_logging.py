"""The iPhone and Watch apps log through ios/Shared/AppLog.swift alone. Its LogLine takes no plain string, so a token, link, friend's code,
position, health figure or server address can't be put in a line (HeadwindTests/AppLogTests.swift checks what does go in). These are the ways
round it."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard

IOS = Path(__file__).resolve().parent.parent / 'ios'
APP = [p for folder in ('Headwind', 'HeadwindWatch', 'HeadwindWidgets', 'LiveActivity', 'Shared') for p in sorted((IOS / folder).rglob('*.swift'))]
LOG = IOS / 'Shared' / 'AppLog.swift'
WAYS_ROUND = re.compile(r'\b(?:print|debugPrint|dump|NSLog|os_log|Logger|OSLog|LogLine|LogChannel)\(|\bstringLiteral:|\bfile\.append\(')


def test_the_apps_log_only_through_applog():
    assert LOG in APP and len(APP) > 50
    found = [f'{p.relative_to(IOS)}:{n}: {line.strip()}' for p in APP if p != LOG
             for n, line in enumerate(p.read_text(encoding='utf-8').splitlines(), 1) if WAYS_ROUND.search(line.split('//')[0])]
    assert not found, 'Log with AppLog.<category>.info("…") instead:\n' + '\n'.join(found)


def test_a_line_takes_only_the_listed_kinds_of_value():
    """A new label is a new way for something private to get in: check it can't, then add it here."""
    taken = re.findall(r'func appendInterpolation(?:<[^>]*>)?\(([^)]*)\)', LOG.read_text(encoding='utf-8'))
    assert taken == ['count: Int', 'seconds: TimeInterval', 'id: UUID?', 'word: Word', '_ line: LogLine', 'fixed: StaticString', 'why error: any Error']


def test_no_line_counts_a_health_figure_or_a_position():
    """count: takes any whole number, and seconds: any number, so what's given to them is checked by name."""
    private = re.compile(r'heartRate|averageHeart|\bhr\b|calorie|kcal|energy|weight|power\b|cadence|steps|sleep|\blat\b|\blng\b|\blon\b|latitude|longitude|'
                         r'course|altitude|distance|battery', re.I)
    given = [(p.name, m) for p in APP for m in re.findall(r'\\\((?:count|seconds): ([^\n]*?)\)(?=[^)]|$)', p.read_text(encoding='utf-8'))]
    assert len(given) > 15
    assert not [g for g in given if private.search(g[1])]
