"""Claude as an AI source next to OpenAI and Ollama: every caller goes through services.ai.Chat, which turns one
message shape (text and base64 image parts) into each provider's own HTTP request. No network: requests.post is faked."""
import email.utils
from http import HTTPStatus
import io
import json
import time

import pytest
import requests
from flask import Flask
from requests.structures import CaseInsensitiveDict

import database
from services import ai, food_vision

IMAGE = {'type': 'image', 'media_type': 'image/jpeg', 'data': 'QUJD'}


def _resp(status=200, body=None, headers=None, raw=None):
    r = requests.Response()
    r.status_code = status
    r.reason = HTTPStatus(status).phrase if status in HTTPStatus._value2member_map_ else ''
    r.headers = CaseInsensitiveDict(headers or {})
    r._content = raw if raw is not None else json.dumps(body if body is not None else {}).encode()
    r.encoding = 'utf-8'
    return r


def claude_reply(text='ok', stop_reason='end_turn'):
    return _resp(body={'type': 'message', 'stop_reason': stop_reason,
                       'content': [{'type': 'thinking', 'thinking': ''}, {'type': 'text', 'text': text}]})


def openai_reply(text='ok'):
    return _resp(body={'choices': [{'message': {'role': 'assistant', 'content': text}}]})


class FakePost:
    """Stands in for requests.post: hands out the replies in order (an exception is raised) and keeps what was sent."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append({'url': url, 'json': json, 'headers': headers, 'timeout': timeout})
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def sent(self):
        return self.calls[-1]['json']

    @property
    def headers(self):
        return self.calls[-1]['headers']


@pytest.fixture
def post(monkeypatch):
    """Install a FakePost; call it with the replies to give. Sleeps between retries are recorded, not slept."""
    sleeps = []
    monkeypatch.setattr(ai.time, 'sleep', sleeps.append)

    def install(*replies):
        fake = FakePost(*replies)
        fake.sleeps = sleeps
        monkeypatch.setattr(ai.requests, 'post', fake)
        return fake
    return install


def _chat(provider, model=None, **kw):
    return ai.make_chat(provider, openai_key='sk-x', claude_key='sk-ant-x', claude_model=model, **kw)


def test_claude_gets_its_own_image_blocks_headers_and_no_temperature(post):
    fake = post(claude_reply())
    reply = _chat('claude')([{'role': 'user', 'content': [{'type': 'text', 'text': 'read'}, IMAGE]}],
                            system='be brief', temperature=0, max_tokens=5)
    assert reply == 'ok'                                  # the thinking block is skipped
    call = fake.calls[0]
    assert call['url'] == 'https://api.anthropic.com/v1/messages'
    assert call['headers']['x-api-key'] == 'sk-ant-x' and call['headers']['anthropic-version'] == '2023-06-01'
    assert call['headers']['anthropic-beta'] == 'server-side-fallback-2026-07-01'
    sent = fake.sent
    assert sent['model'] == 'claude-opus-5-5' and sent['system'] == 'be brief'
    assert sent['messages'][0]['content'][1] == {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': 'QUJD'}}
    assert 'temperature' not in sent                      # current Claude models reject it
    assert sent['max_tokens'] >= 16000                    # room for thinking as well as the reply
    assert sent['output_config'] == {'effort': 'medium'} and sent['fallbacks'] == 'default'
    assert 'betas' not in sent                            # the beta is a header, not a body field
    assert call['timeout'] == (ai._CONNECT_TIMEOUT, ai._TIMEOUT)


def test_haiku_is_sent_without_fallbacks(post):
    fake = post(claude_reply())
    _chat('claude', 'claude-haiku-5-5')([{'role': 'user', 'content': 'hi'}])
    assert 'fallbacks' not in fake.sent and 'anthropic-beta' not in fake.headers
    assert 'system' not in fake.sent


def test_claude_json_is_unwrapped_from_a_code_fence(post):
    post(claude_reply('Here you go:\n```json\n{"items": [1, 2]}\n```'))
    assert json.loads(_chat('claude')([{'role': 'user', 'content': 'x'}], json=True)) == {'items': [1, 2]}


def test_a_claude_refusal_raises_rather_than_returning_empty_text(post):
    post(claude_reply('', 'refusal'))
    with pytest.raises(ai.AIDeclined):
        _chat('claude')([{'role': 'user', 'content': 'x'}])


def test_openai_gets_a_data_url_and_json_mode(post):
    fake = post(openai_reply('{}'))
    assert _chat('openai')([{'role': 'user', 'content': [{'type': 'text', 'text': 'read'}, IMAGE]}],
                           system='sys', json=True, temperature=0, max_tokens=50) == '{}'
    call = fake.calls[0]
    assert call['url'] == 'https://api.openai.com/v1/chat/completions'
    assert call['headers'] == {'Authorization': 'Bearer sk-x'}
    sent = fake.sent
    assert sent['model'] == 'gpt-4o' and sent['max_tokens'] == 50
    assert sent['messages'][0] == {'role': 'system', 'content': 'sys'}
    assert sent['messages'][1]['content'][1] == {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,QUJD', 'detail': 'high'}}
    assert sent['response_format'] == {'type': 'json_object'} and sent['temperature'] == 0


def test_openai_sends_temperature_and_json_mode_only_when_asked(post):
    fake = post(_resp(body={'choices': [{'message': {'content': None}}]}))
    assert _chat('openai')([{'role': 'user', 'content': 'hi'}]) == ''      # no content comes back as ''
    assert set(fake.sent) == {'model', 'messages', 'max_tokens'}
    assert fake.sent['messages'] == [{'role': 'user', 'content': 'hi'}]


def test_ollama_posts_to_its_own_url_and_waits_longer(post):
    fake = post(openai_reply())
    chat = ai.make_chat('ollama', ollama_url='http://nas:11434/', ollama_model='qwen3')
    chat([{'role': 'user', 'content': 'hi'}])
    call = fake.calls[0]
    assert call['url'] == 'http://nas:11434/v1/chat/completions' and fake.sent['model'] == 'qwen3'
    assert call['headers'] == {'Authorization': 'Bearer ollama'}
    assert call['timeout'] == (ai._CONNECT_TIMEOUT, ai._OLLAMA_TIMEOUT)
    _chat('openai', timeout=60)([{'role': 'user', 'content': 'hi'}])
    assert fake.calls[1]['timeout'] == (ai._CONNECT_TIMEOUT, 60)      # Settings → Test passes its own


def test_an_api_error_reads_as_the_apis_own_message(post):
    fake = post(_resp(401, {'type': 'error', 'error': {'type': 'authentication_error', 'message': 'invalid x-api-key'}}))
    with pytest.raises(ai.AIError) as e:
        _chat('claude')([{'role': 'user', 'content': 'x'}])
    assert str(e.value) == 'invalid x-api-key' and e.value.status == 401
    assert len(fake.calls) == 1                           # a 401 isn't retried
    post(_resp(404, {'error': 'model "qwen9" not found, try pulling it first'}))       # Ollama's own shape
    with pytest.raises(ai.AIError, match='model "qwen9" not found'):
        ai.make_chat('ollama')([{'role': 'user', 'content': 'x'}])
    post(_resp(400, raw=b'<html>Bad Request</html>'))
    with pytest.raises(ai.AIError, match='^OpenAI returned 400'):
        _chat('openai')([{'role': 'user', 'content': 'x'}])


def test_a_429_is_retried_after_the_servers_retry_after(post):
    fake = post(_resp(429, {'error': {'message': 'Rate limit reached'}}, {'retry-after': '2'}), openai_reply('done'))
    assert _chat('openai')([{'role': 'user', 'content': 'x'}]) == 'done'
    assert len(fake.calls) == 2 and fake.sleeps == [2.0]


def test_server_errors_are_retried_twice_then_reported(post):
    fake = post(_resp(529, {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}))
    with pytest.raises(ai.AIError, match='^Overloaded$'):
        _chat('claude')([{'role': 'user', 'content': 'x'}])
    assert len(fake.calls) == 3 and len(fake.sleeps) == 2
    assert 0.375 <= fake.sleeps[0] <= 0.5 and 0.75 <= fake.sleeps[1] <= 1.0      # 0.5 s doubling, less up to a quarter


def test_x_should_retry_overrides_the_status(post):
    fake = post(_resp(500, {'error': {'message': 'no'}}, {'x-should-retry': 'false'}))
    with pytest.raises(ai.AIError):
        _chat('claude')([{'role': 'user', 'content': 'x'}])
    assert len(fake.calls) == 1


def test_connection_errors_are_retried_and_then_name_the_host(post):
    fake = post(requests.ConnectionError('refused'), openai_reply('back'))
    assert ai.make_chat('ollama')([{'role': 'user', 'content': 'x'}]) == 'back'
    fake = post(requests.ConnectionError('refused'))
    with pytest.raises(ai.AIError, match='Headwind could not connect to Ollama at localhost:11434'):
        ai.make_chat('ollama')([{'role': 'user', 'content': 'x'}])
    assert len(fake.calls) == 3


def test_a_timeout_is_not_retried(post):
    fake = post(requests.ReadTimeout('slow'))
    with pytest.raises(ai.AIError, match="didn't reply within 60 seconds"):
        _chat('claude', timeout=60)([{'role': 'user', 'content': 'x'}])
    assert len(fake.calls) == 1


def test_retry_after_reads_milliseconds_seconds_and_dates():
    assert ai._retry_after({'retry-after-ms': '1500'}) == 1.5
    assert ai._retry_after({'retry-after': '3'}) == 3.0
    assert 8 < ai._retry_after({'retry-after': email.utils.formatdate(time.time() + 10, usegmt=True)}) <= 10
    assert ai._retry_after({'retry-after': 'soon'}) is None and ai._retry_after({}) is None
    assert ai._backoff(_resp(429, headers={'retry-after': '600'}), 0) <= 0.5          # an hour's wait isn't honoured


def test_no_key_means_no_chat():
    assert ai.make_chat('claude', openai_key='sk-x') is None
    assert ai.make_chat('openai', claude_key='sk-ant-x') is None
    assert ai.make_chat('ollama').model == 'llama3.2'


def test_meal_photo_reader_works_through_claude(monkeypatch, post):
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (20, 20), 'red').save(buf, 'PNG')
    fake = post(claude_reply('```json\n' + json.dumps({'name': 'Beans on toast', 'confidence': 'high', 'items': [
        {'name': 'Beans', 'portion': '200 g', 'calories': 160, 'protein': 10, 'carbs': 26, 'fat': 1, 'fibre': 8}]}) + '\n```'))
    monkeypatch.setattr(food_vision, 'get_chat', lambda: _chat('claude'))
    out = food_vision.estimate_meal(buf.getvalue())
    assert out['name'] == 'Beans on toast' and out['totals']['calories'] == 160
    image = fake.sent['messages'][0]['content'][1]
    assert image['type'] == 'image' and image['source']['media_type'] == 'image/jpeg'



def _meal(monkeypatch, items):
    """estimate_meal on a tiny photo, with the AI replying these items."""
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (20, 20), 'red').save(buf, 'PNG')
    sent = []
    def chat(messages, **kw):
        sent.append(messages[0]['content'][0]['text'])
        return json.dumps({'name': 'Lunch', 'confidence': 'medium', 'items': items})
    monkeypatch.setattr(food_vision, 'get_chat', lambda: chat)
    return food_vision.estimate_meal(buf.getvalue()), sent[0]


def test_meal_photo_asks_for_sugar_and_totals_it(monkeypatch):
    out, prompt = _meal(monkeypatch, [
        {'name': 'Curry', 'calories': 500, 'protein': 30, 'carbs': 20, 'fat': 30, 'fibre': 4, 'sugar': 9.5},
        {'name': 'Mango lassi', 'calories': 200, 'protein': 6, 'carbs': 35, 'fat': 4, 'fibre': 1, 'sugar': 30}])
    assert '"sugar": number' in prompt and 'TOTAL sugars' in prompt
    assert [i['sugar'] for i in out['items']] == [9.5, 30] and out['totals']['sugar'] == 39.5


def test_meal_photo_sugar_is_unknown_when_not_given(monkeypatch):
    out, _ = _meal(monkeypatch, [{'name': 'Rice', 'calories': 300, 'protein': 6, 'carbs': 65, 'fat': 1, 'fibre': 1}])
    assert out['items'][0]['sugar'] is None and out['totals']['sugar'] is None      # not 0: logged as unknown


def test_meal_photo_sugar_totals_the_items_that_give_it(monkeypatch):
    out, _ = _meal(monkeypatch, [
        {'name': 'Rice', 'calories': 300, 'protein': 6, 'carbs': 65, 'fat': 1, 'fibre': 1},
        {'name': 'Chutney', 'calories': 50, 'protein': 0, 'carbs': 12, 'fat': 0, 'fibre': 0, 'sugar': '11'}])
    assert out['totals']['sugar'] == 11

@pytest.fixture
def app(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    app.secret_key = 'test'
    app.teardown_appcontext(database.close_db)
    from routes.settings import bp
    app.register_blueprint(bp, url_prefix='/settings')
    with app.app_context():
        database.migrate_db()
        database.get_db().execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        database.get_db().commit()
    return app


def test_settings_keep_the_claude_key_and_errors_name_claude(app):
    c = app.test_client()
    c.post('/settings/ai', data={'aiProvider': 'claude', 'claudeKey': 'sk-ant-1', 'claudeModel': 'claude-sonnet-5-5'})
    c.post('/settings/ai', data={'aiProvider': 'claude', 'claudeKey': ''})          # blank: keep the saved key
    with app.app_context():
        s = database.query_db('SELECT aiProvider, claudeKey, claudeModel FROM Settings WHERE id=1', one=True)
        assert (s['aiProvider'], s['claudeKey'], s['claudeModel']) == ('claude', 'sk-ant-1', 'claude-sonnet-5-5')
        chat = ai.get_chat()
        assert (chat.provider, chat.model) == ('claude', 'claude-sonnet-5-5')
        database.get_db().execute("UPDATE Settings SET claudeKey=NULL WHERE id=1")
        assert ai.get_chat() is None
        assert ai.missing_key_message() == 'Add a Claude API key in Settings → AI to use AI features.'


@pytest.mark.parametrize('provider, text', [
    (None, 'Set up an AI provider in Settings → AI to get a training plan.'),
    ('openai', 'Set up an AI provider in Settings → AI to get a training plan.'),      # the form starts with OpenAI, so it is not a choice
    ('claude', 'Add a Claude API key in Settings → AI to get a training plan.'),
])
def test_without_a_key_only_claude_is_named(app, provider, text):
    with app.app_context():
        db = database.get_db()
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        db.execute('UPDATE Settings SET aiProvider=?, openaiKey=NULL, claudeKey=NULL WHERE id=1', [provider])
        db.commit()
        assert ai.get_chat() is None
        assert ai.missing_key_message('to get a training plan') == text


def test_a_server_without_settings_names_no_provider(app):
    with app.app_context():
        database.get_db().execute('DELETE FROM Settings')
        assert ai.missing_key_message() == 'Set up an AI provider in Settings → AI to use AI features.'


def test_test_ai_button_uses_the_typed_claude_settings(app, post):
    fake = post(claude_reply())
    r = app.test_client().post('/settings/test-ai', data={'aiProvider': 'claude', 'claudeKey': 'sk-ant-typed',
                                                          'claudeModel': 'claude-haiku-5-5'})
    assert r.get_json()['model'] == 'claude-haiku-5-5' and fake.sent['model'] == 'claude-haiku-5-5'
    assert fake.headers['x-api-key'] == 'sk-ant-typed' and fake.calls[0]['timeout'][1] == 60
    r = app.test_client().post('/settings/test-ai', data={'aiProvider': 'claude'})
    assert r.status_code == 400


def test_test_ai_button_shows_a_bad_keys_message(app, post):
    post(_resp(401, {'error': {'message': 'Incorrect API key provided: sk-bad. You can find your API key at https://platform.openai.com/account/api-keys.',
                               'type': 'invalid_request_error', 'code': 'invalid_api_key'}}))
    r = app.test_client().post('/settings/test-ai', data={'aiProvider': 'openai', 'openaiKey': 'sk-bad'})
    assert r.status_code == 400 and r.get_json()['error'].startswith('Incorrect API key provided: sk-bad.')
