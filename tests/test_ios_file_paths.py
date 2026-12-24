"""The iPhone and Watch apps keep their files in Application Support, whose name has a space. URL.path() writes it "Application%20Support", which no
file call finds: the crash journal was never written, and the Watch never uploaded by itself, until 2026-12-24."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard
IOS = Path(__file__).resolve().parent.parent / 'ios'
ENCODED = re.compile(r'(?:atPath|contentsOfFile|forWritingAtPath|forReadingAtPath|toPath):[^,\n]*\.path\((?:percentEncoded: true)?\)')


def test_no_file_call_gets_a_percent_encoded_path():
    files = list(IOS.rglob('*.swift'))
    assert files
    bad = [f'{f.relative_to(IOS)}:{n}: {line.strip()[:120]}' for f in files
           for n, line in enumerate(f.read_text(encoding='utf-8').splitlines(), 1) if ENCODED.search(line)]
    assert not bad, 'use .path(percentEncoded: false), or the call that takes the URL:\n' + '\n'.join(bad)
