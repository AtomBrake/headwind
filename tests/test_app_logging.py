"""The iPhone and Watch apps log through ios/Shared/AppLog.swift alone. Its LogLine takes no plain string, so a token, link, friend's code,
position, health figure or server address can't be put in a line (HeadwindTests/AppLogTests.swift checks what does go in). These are the ways
round it.

The Android app logs through android/…/core/AppLog.kt alone. A value goes in a line only as a LogValue, which has no kind for a string
(AppLogTest.kt). Kotlin can't refuse a string that was put together as the words of the line, so that is checked here."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard

IOS = Path(__file__).resolve().parent.parent / 'ios'
APP = [p for folder in ('Headwind', 'HeadwindWatch', 'HeadwindWidgets', 'LiveActivity', 'Shared') for p in sorted((IOS / folder).rglob('*.swift'))]
LOG = IOS / 'Shared' / 'AppLog.swift'
WAYS_ROUND = re.compile(r'\b(?:print|debugPrint|dump|NSLog|os_log|Logger|OSLog|LogLine|LogChannel)\(|\bstringLiteral:|\bfile\.append\(')

PRIVATE = re.compile(r'heartRate|averageHeart|\bhr\b|calorie|kcal|energy|weight|power\b|cadence|steps|sleep|\blat\b|\blng\b|\blon\b|latitude|longitude|'
                     r'course|altitude|distance|battery', re.I)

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
    given = [(p.name, m) for p in APP for m in re.findall(r'\\\((?:count|seconds): ([^\n]*?)\)(?=[^)]|$)', p.read_text(encoding='utf-8'))]
    assert len(given) > 15
    assert not [g for g in given if PRIVATE.search(g[1])]


ANDROID = Path(__file__).resolve().parent.parent / 'android' / 'app' / 'src' / 'main' / 'java'
KOTLIN = sorted(ANDROID.rglob('*.kt'))
ANDROID_LOG = next(p for p in KOTLIN if p.name == 'AppLog.kt')
ANDROID_WAYS_ROUND = re.compile(r'\b(?:print|println|printStackTrace|LogChannel|LogFile)\(|\bandroid\.util\.Log\b|\bLog\.\w+\(|\bTimber\b|\bSystem\.(?:out|err)\b'
                                r'|\bfile\??\.append\(|\bAppLog\.file\??\.append\(')
# The words of a line: a string between plain quotes, with no $ in it, and then a comma or the end.
WORDS = re.compile(r'\s*"(?:[^"\\$\n]|\\[^$])*"\s*[,)]')


def _outside_comments(p):
    return re.sub(r'(?<![*"\w])/\*.*?\*/', lambda m: '\n' * m[0].count('\n'), p.read_text(encoding='utf-8'), flags=re.S)


def test_the_android_app_logs_only_through_applog():
    assert len(KOTLIN) > 25
    found = [f'{p.relative_to(ANDROID)}:{n}: {line.strip()}' for p in KOTLIN if p != ANDROID_LOG
             for n, line in enumerate(_outside_comments(p).splitlines(), 1) if ANDROID_WAYS_ROUND.search(re.sub(r'(?<!:)//.*', '', line))]
    assert not found, 'Log with AppLog.<category>.info("…") instead:\n' + '\n'.join(found)


def test_the_words_of_an_android_line_are_plain():
    calls = 0
    for p in KOTLIN:
        if p == ANDROID_LOG:
            continue
        text = _outside_comments(p)
        assert not re.search(r'=\s*AppLog\.(?!file)\w+|\bwith\(AppLog|AppLog\.\w+\s*\.\s*(?:run|apply|let|also)\b', text), f'{p.name}: call AppLog.<category> directly'
        starts = [m.end() for m in re.finditer(r'\bAppLog\.(?!file)\w+\s*\.\s*(?:info|error)\(', text)]
        if 'LogValue.' in text:
            starts += [m.end() for m in re.finditer(r'(?<![\w.])(?:LogValue\.)?line\((?=\s*["\w])', text)]
        for at in starts:
            calls += 1
            assert WORDS.match(text, at), f'{p.name}:{text.count(chr(10), 0, at) + 1}: put the value in as a LogValue: {text[at:at + 80]!r}'
    assert calls >= 5
    for bad in ('"Paired with $host")', '"Paired with ${pairing.host}")', 'message)', '"a" + host)'):
        assert not WORDS.match(bad)
    assert WORDS.match('"Paired, server API {}", count(api))') and WORDS.match('"Unpaired")')


def test_an_android_line_takes_only_the_listed_kinds_of_value():
    """A new kind is a new way for something private to get in: check it can't, then add it here."""
    text = ANDROID_LOG.read_text(encoding='utf-8')
    assert 'class LogValue private constructor(' in text
    taken = re.findall(r'fun (\w+\([^)]*\))(?:: LogValue)? (?:= LogValue\(|\{\s+val parts)', text)
    assert taken == ['count(n: Int)', 'seconds(s: Double)', 'id(id: UUID?)', 'word(word: Enum<*>)', 'line(words: String, vararg values: LogValue)',
                     'why(error: Throwable)']


def test_no_android_line_counts_a_health_figure_or_a_position():
    given = [(p.name, m) for p in KOTLIN if p != ANDROID_LOG and 'LogValue.' in p.read_text(encoding='utf-8')
             for call in re.findall(r'AppLog\.(?!file)\w+\.(?:info|error)\(.*', _outside_comments(p))
             for m in re.findall(r'\b(?:count|seconds)\((.*?)\)(?=[,)]|$)', call)]
    assert given and not [g for g in given if PRIVATE.search(g[1])]
