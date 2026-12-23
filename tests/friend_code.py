"""For tests that need a friend's feed token: exchange the one-time code a friend is given (services/friend_codes.py), as their Headwind does."""
from routes import friends
from services import feed_tokens


def spend(client, made, claim='c' * 64):
    """The reply that made the code, with the token it was exchanged for as `token`."""
    friends._code_limiter._hits.clear()                     # a run makes more codes a minute than one address may try
    invite = feed_tokens.read_code(made['code'])[2]
    r = client.post('/api/friend-code', json={'invite': invite, 'claim': claim})
    assert r.status_code == 200, r.get_data(as_text=True)
    return {**made, 'token': r.get_json()['token']}
