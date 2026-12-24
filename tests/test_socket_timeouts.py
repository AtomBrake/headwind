"""No code changes the whole process's socket timeout. socket.setdefaulttimeout is shared by every thread, so two calls that set it and put it
back at once can leave it set for good, and every socket without its own timeout (a slow download) is then cut off. Each client sets its own."""
import pathlib

import pytest

pytestmark = pytest.mark.guard
ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_nothing_sets_the_process_wide_socket_timeout():
    found = [f'{p.relative_to(ROOT)}:{n}' for top in ('services', 'routes') for p in sorted((ROOT / top).rglob('*.py'))
             for n, text in enumerate(p.read_text(encoding='utf-8').splitlines(), 1)
             if 'setdefaulttimeout(' in text and not text.lstrip().startswith('#')]
    for p in ('app.py', 'database.py', 'docker_entrypoint.py'):
        found += [f'{p}:{n}' for n, text in enumerate((ROOT / p).read_text(encoding='utf-8').splitlines(), 1) if 'setdefaulttimeout(' in text]
    assert found == []


def test_the_prefix_survey_gives_up_on_its_own():
    from services import mqtt_prefix
    assert mqtt_prefix._client('test').connect_timeout == 5
