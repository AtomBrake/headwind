"""Pairing a phone with a one-time code that the owner allows (services/pairing.py, routes/phones.py)."""
import logging

import pytest

import database
from services import feed_tokens, pairing
from services.demo import RateLimiter
from tests.test_ios_api import phone  # noqa: F401  (a fixture)

CLAIM = 'c' * 43
OTHER = 'o' * 43


@pytest.fixture
def web(phone, monkeypatch):  # noqa: F811
    from routes import phones
    monkeypatch.setattr(phones, '_pair_limiter', RateLimiter(limit=1000, window=60))
    return phone


def made(web):
    """The code on a new page, and its id."""
    j = web.web.post('/phones/pairing', json={}).get_json()
    assert j['link'].startswith('headwind://pair?u=https%3A%2F%2Fh.example&c=hwp_') and j['qr'].startswith('data:image/png') and 'token' not in j
    return j['link'].split('&c=')[1], j['id']


def ask(web, code, claim=CLAIM, name='iPhone of Sam'):
    return web.app_.test_client().post('/api/pair', json={'code': code, 'claim': claim, 'name': name})


def state(web, code_id):
    return web.web.get(f'/phones/pairing/{code_id}').get_json()


def answer(web, code_id, what='allow', **body):
    return web.web.post(f'/phones/pairing/{code_id}/{what}', json=body)


def opens(web, token):
    return web.app_.test_client().get('/api/v1/ping', headers={'Authorization': 'Bearer ' + token}).status_code == 200


def rows(web, sql, *args):
    with web.app_.app_context():
        return [tuple(r) for r in database.get_db().execute(sql, args)]


def test_a_phone_gets_its_token_once_the_owner_allows_it(web):
    code, n = made(web)
    assert state(web, n) == {'state': 'open'}
    first = ask(web, code)
    assert first.status_code == 202 and first.headers['Cache-Control'] == 'no-store'
    waiting = first.get_json()
    assert waiting['state'] == 'waiting' and len(waiting['number']) == 4 and 'token' not in waiting
    assert state(web, n) == {'state': 'asking', 'name': 'iPhone of Sam', 'number': waiting['number']}
    assert ask(web, code).get_json() == waiting                         # it asks again until there is an answer
    assert rows(web, "SELECT COUNT(*) FROM DeviceToken WHERE name<>'iPhone'") == [(0,)]
    assert answer(web, n, name='My phone').get_json() == {'ok': True}
    r = ask(web, code)
    token = r.get_json()['token']
    assert r.status_code == 200 and token.startswith('hw_') and r.headers['Cache-Control'] == 'no-store' and opens(web, token)
    assert ask(web, code).get_json()['token'] == token                  # the reply was lost
    assert state(web, n) == {'state': 'allowed'} and answer(web, n).status_code == 409
    assert rows(web, 'SELECT name FROM DeviceToken ORDER BY id DESC LIMIT 1') == [('My phone',)]
    kept = str(rows(web, 'SELECT * FROM PairCode')) + str(rows(web, 'SELECT * FROM DeviceToken'))
    assert code not in kept and token not in kept and CLAIM not in kept


def test_a_code_works_for_one_phone(web):
    code, n = made(web)
    ask(web, code)
    other = ask(web, code, OTHER)
    unknown = ask(web, 'hwp_' + 'x' * 43)
    assert other.status_code == unknown.status_code == 403 and other.get_json() == unknown.get_json() == {'error': pairing.REFUSED}
    answer(web, n)
    assert ask(web, code, OTHER).get_json() == {'error': pairing.REFUSED}


def test_a_phone_that_is_not_allowed_gets_nothing(web):
    code, n = made(web)
    ask(web, code)
    assert answer(web, n, 'deny').status_code == 200
    r = ask(web, code)
    assert r.status_code == 403 and r.get_json() == {'error': pairing.DENIED, 'denied': True}
    assert answer(web, n).status_code == 409 and state(web, n) == {'state': 'denied'}
    assert ask(web, code, OTHER).get_json() == {'error': pairing.REFUSED}
    assert rows(web, 'SELECT COUNT(*) FROM DeviceToken') == [(1,)]


def test_codes_run_out(web):
    with web.app_.app_context():
        d = database.get_db()
        code, n = pairing.start(d, now=1000)
        assert pairing.ask(d, code, CLAIM, 'A', now=1000 + pairing.TTL) is None and pairing.state(d, n, now=1000 + pairing.TTL) == {'state': 'ended'}
        code, n = pairing.start(d, now=1000)
        used = 1000 + pairing.TTL - 1
        assert pairing.ask(d, code, CLAIM, 'A', now=used)[0] == 'asked'
        late = used + pairing.ALLOW_S
        assert pairing.ask(d, code, CLAIM, 'A', now=late - 1)[0] == 'waiting' and pairing.asking(d, now=late - 1) == n
        assert pairing.ask(d, code, CLAIM, 'A', now=late) is None and pairing.asking(d, now=late) is None
        assert not pairing.answer(d, n, True, now=late)
        assert pairing.answer(d, n, True, now=late - 1)
        assert pairing.ask(d, code, CLAIM, 'A', now=late + pairing.RETRY_S - 2)[0] == 'allowed'
        assert pairing.ask(d, code, CLAIM, 'A', now=late + pairing.RETRY_S) is None


def test_a_new_code_ends_the_one_before(web):
    old, n = made(web)
    ask(web, old)
    new, m = made(web)
    assert ask(web, old).status_code == 403 and answer(web, n).status_code == 409 and state(web, n) == {'state': 'ended'}
    assert ask(web, new).status_code == 202


def test_a_code_no_phone_used_cannot_be_allowed(web):
    _, n = made(web)
    assert answer(web, n).status_code == 409 and state(web, n) == {'state': 'open'}


def test_a_phone_revoked_at_once_cannot_fetch_its_token(web):
    code, n = made(web)
    ask(web, code)
    answer(web, n)
    token = ask(web, code).get_json()['token']
    web.web.post('/phones/%d/revoke' % rows(web, 'SELECT MAX(id) FROM DeviceToken')[0][0])
    assert ask(web, code).status_code == 403 and not opens(web, token)


def test_what_is_not_a_request_is_refused(web):
    c = web.app_.test_client()
    code, n = made(web)
    for body in (None, [], 'x', {}, {'code': code}, {'code': code, 'claim': 'short'}, {'code': 7, 'claim': CLAIM}, {'code': code, 'claim': ['c' * 43]},
                 {'code': code[4:], 'claim': CLAIM}, {'code': 'hwp_' + 'x' * 1000, 'claim': CLAIM}):
        assert c.post('/api/pair', json=body).status_code == 403, body
    assert state(web, n) == {'state': 'open'}
    assert c.get('/phones/pairing/%d' % n).status_code == 302 and c.post('/phones/pairing/%d/allow' % n, json={}).status_code == 302


def test_a_name_from_the_phone_is_plain_and_short(web, caplog):
    code, n = made(web)
    with caplog.at_level(logging.INFO):
        ask(web, code, name='<b>Sam</b>\nSecurity: x' + 'y' * 100)
        answer(web, n)
    name = state(web, n) and rows(web, 'SELECT name FROM DeviceToken ORDER BY id DESC LIMIT 1')[0][0]
    assert name.startswith('<b>Sam</b>Security: x') and len(name) == 60
    page = web.web.get('/settings/phones').get_data(as_text=True)
    assert '&lt;b&gt;Sam' in page and '<b>Sam' not in page
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith('Security:')]
    assert [s.split(' from ')[0] for s in said] == ['Security: phone asks to pair', 'Security: phone paired'] and code not in caplog.text


def test_the_page_opened_again_asks(web):
    code, n = made(web)
    assert 'data-asking=""' in web.web.get('/settings/phones').get_data(as_text=True)
    ask(web, code)
    assert f'data-asking="{n}"' in web.web.get('/settings/phones').get_data(as_text=True)


def test_too_many_tries_wait(web, monkeypatch):
    from routes import phones
    monkeypatch.setattr(phones, '_pair_limiter', RateLimiter(limit=3, window=60))
    tries = [ask(web, 'hwp_' + 'x' * 43) for _ in range(4)]
    assert [r.status_code for r in tries] == [403, 403, 403, 429] and int(tries[3].headers['Retry-After']) > 0


def test_a_friend_code_is_no_pairing_code(web):
    code, _ = made(web)
    assert feed_tokens.read_code(code) is None and feed_tokens.read_code(f'headwind://pair?u=https%3A%2F%2Fh.example&c={code}') is None
