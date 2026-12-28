"""Per-install signing key and admin login. Anything unset or still a publicly-known placeholder (the old
Compose / .env.example values) is replaced by a random value generated once and kept beside the database, so a
default install is never reachable with a guessable key or password. Real values from the environment win."""
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections import namedtuple

from werkzeug.security import check_password_hash, generate_password_hash

log = logging.getLogger(__name__)

PLACEHOLDER_KEYS = {'', 'dev-secret', 'change-me-please', 'change-me-to-a-random-string'}
PLACEHOLDER_PASSWORDS = {'', 'changeme', 'password', 'admin'}


def _data_dir():
    from config import Config
    return os.path.dirname(os.path.abspath(Config.DATABASE.replace('sqlite:///', '')))


def _path(name):
    return os.path.join(_data_dir(), name)


def _write_private(path, text, new=False):
    """Write a file only its owner can read. new: only if there is none yet, returning False when there is (another process made it first)."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | (os.O_EXCL if new else os.O_TRUNC), 0o600)
    except FileExistsError:
        if new:
            return False
        raise
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)
    return True


def _wait_for(read):
    """What another process is writing, once read() gets it: it made the file a moment ago (os.O_EXCL), so it may not have written it yet.
    None if it still hasn't after a few seconds."""
    for _ in range(50):
        got = read()
        if got:
            return got
        time.sleep(0.1)
    return None


def _read_text(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return None


def secret_key(env_value, db_path):
    """Env value if it's a real secret, else a persisted random key. Takes the db path explicitly because the
    Config class calls this while it is still being defined."""
    if env_value not in PLACEHOLDER_KEYS:
        return env_value
    path = os.path.join(os.path.dirname(os.path.abspath(db_path)), '.secret_key')
    try:
        with open(path, encoding='utf-8') as f:
            key = f.read().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_hex(32)
    try:
        if not _write_private(path, key, new=True):      # another process (a second web worker) made it first: use that one
            theirs = _wait_for(lambda: _read_text(path))
            if theirs:
                return theirs
            _write_private(path, key)                     # made but never written: the process that made it has gone
    except OSError as e:
        log.warning('Could not persist signing key (%s) — sessions will reset on restart', e)
    return key


def instance_id(key=None):
    """8 hex characters that tell this Headwind from any other: its session cookie's name, its MQTT client ids, and the value it claims its
    MQTT prefix with (services/mqtt_prefix.py). Worked out from the signing key (Config.SECRET_KEY unless key is given), so it's the same in
    every process and after every restart, and different in two containers that are otherwise the same: the database path is /data/bike.db in
    every one. A hash of the key with a label of its own, so it gives nothing of the key away and is no help in signing a cookie."""
    if key is None:
        from config import Config
        key = Config.SECRET_KEY
    return hashlib.sha256(b'headwind instance id\0' + str(key).encode()).hexdigest()[:8]


def _login_file():
    return _path('.admin_login')


# The saved login (.admin_login) is JSON: {username, password_hash, env_sig}, plus "generated" while the password is the
# one made for first login. password_hash is werkzeug's
# "scrypt:...$salt$hash" string, so a future User table can take username and password_hash over as they are.
# "totp" and "recovery" are the second step at sign-in, when it's on: the sealed secret and the hashes of the recovery codes (services/totp.py).
Login = namedtuple('Login', 'username password_hash env_password generated totp recovery', defaults=(None, ()))
Login.__doc__ = ('The login in force: password_hash when it comes from .admin_login, else env_password (the environment\'s, '
                 'which is plain there anyway).')

MIN_PASSWORD, MAX_PASSWORD = 10, 256
COMMON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'common_passwords.bin')     # made by scripts/common_passwords.py
_COMMON_BYTES = 6

_unsaved = None      # the login file's contents when the data folder wouldn't take them: kept for the life of the process
_generated = None    # the generated password in plain, while it's in force and this process made it (the console)
_av = None           # (what it was worked out from, auth_version): see _av_key
_sig_checked = None  # ((env_sig, the environment's credentials), whether they match): see _env_sig_matches


def _env_creds():
    return f"{os.environ.get('APP_USERNAME', '')}\0{os.environ.get('APP_PASSWORD', '')}"


def _same_env_creds(creds):
    """creds and the ways of writing the same login: APP_USERNAME unset or blank is the username admin (_env_user), so a login saved
    with it unset (python app.py, the old Windows app) still wins under docker-compose.yml, which sets APP_USERNAME=admin."""
    user, pw = creds.split('\0', 1)
    if (user.strip() or 'admin') == 'admin':
        return list(dict.fromkeys([creds, f'\0{pw}', f'admin\0{pw}']))
    return [creds]


def _env_sig():
    """Which credentials the environment (Compose / .env) supplied when the login was saved: a salted, slow hash of them, as a
    password's is, so the login file doesn't give the environment's password away to someone with the data folder."""
    return generate_password_hash(_env_creds())


def _old_env_sig(creds):
    """env_sig as it was written before 0.7.41: a quick, unsalted hash."""
    return hashlib.sha256(creds.encode()).hexdigest()[:16]


def _env_sig_matches(recorded):
    """Whether the login file's env_sig is of the environment's credentials now. Slow to work out, and asked on every
    admin_login, so the answer is kept until either changes."""
    global _sig_checked
    key = (recorded, _env_creds())
    if _sig_checked and _sig_checked[0] == key:
        return _sig_checked[1]
    if '$' in recorded:
        ok = any(check_password_hash(recorded, c) for c in _same_env_creds(key[1]))
    else:
        ok = any(hmac.compare_digest(recorded, _old_env_sig(c)) for c in _same_env_creds(key[1]))
    _sig_checked = (key, ok)
    return ok


def _env_user():
    return os.environ.get('APP_USERNAME', '').strip() or 'admin'


def _read_login_file():
    if _unsaved is not None:
        return _unsaved
    try:
        with open(_login_file(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) and (d.get('password_hash') or d.get('password')) else None
    except (FileNotFoundError, ValueError, OSError):
        return None


def _save(d, new=False):
    """Write the login file. If the data folder won't take it (read-only), keep it in memory until Headwind restarts. new: only if there is
    no login file, returning None when another process has just made one."""
    global _unsaved, _av
    _av = None
    try:
        if not _write_private(_login_file(), json.dumps(d), new):
            return None
        _unsaved = None
        return True
    except OSError as e:
        _unsaved = d
        log.warning('Could not save the admin login to %s (%s): it is kept in memory until Headwind restarts', _login_file(), e)
        return False


def _saved_login():
    """The login file, with a plain password from before hashing replaced by its hash (start-up does this first)."""
    d = _read_login_file()
    if d and not d.get('password_hash'):
        pw = d.pop('password')
        d['password_hash'] = generate_password_hash(pw)
        if _save(d):
            log.info('The admin password in %s is now stored as a hash', _login_file())
    return d


def admin_login():
    """The Login in force. One rule: the saved login (first-boot generated, or changed in Settings) wins for as long as
    the environment credentials are the same ones it was saved against; if the operator edits the environment/.env to
    something new, that wins instead. So a Settings password change survives container recreation even when Compose
    keeps supplying the original credentials, but editing .env still takes effect (the way back in after a forgotten
    password)."""
    env_user = _env_user()
    env_pw = os.environ.get('APP_PASSWORD', '')
    env_real = env_pw not in PLACEHOLDER_PASSWORDS
    d = _saved_login()
    if d:
        recorded = d.get('env_sig')
        # files written before env_sig existed: honour them only in the old situation (placeholder env)
        if (isinstance(recorded, str) and recorded and _env_sig_matches(recorded)) or (recorded is None and not env_real):
            if recorded and '$' not in recorded:               # the quick hash from before: write the slow one in its place
                d['env_sig'] = _env_sig()
                _save(d)
            return Login(d.get('username') or env_user, d['password_hash'], None, bool(d.get('generated')),
                         d.get('totp'), tuple(d.get('recovery') or ()))
    if env_real:
        return Login(env_user, None, env_pw, False)
    return _generate(env_user, replace=d is not None or os.path.exists(_login_file()))


def _generate(username, replace=True):
    """A new password for first login, saved and logged. Not replacing one (no login file yet), several processes starting at once (the web
    workers and the background worker) may all get here: the first to make the file wins, and the others take its login, so only one
    password is logged and it's the one that works."""
    global _generated
    pw = secrets.token_urlsafe(12)
    d = {'username': username, 'password_hash': generate_password_hash(pw), 'env_sig': _env_sig(), 'generated': True}
    saved = _save(d, new=not replace)
    if saved is None:
        if _wait_for(_read_login_file):
            return admin_login()
        saved = _save(d)                                   # made but never written: the process that made it has gone
    kept = (f'Only a hash of it is kept, in {_login_file()}.' if saved
            else "It couldn't be saved, so it works until Headwind restarts.")
    _generated = pw
    log.warning('\n%s\n  No admin password configured — generated one for first login:\n    username: %s\n    password: %s\n'
                '  The setup wizard then asks for your own username and your own password. This one is for the first sign-in only, and\n'
                '  it stops working once you choose one. %s\n%s', '=' * 64, username, pw, kept, '=' * 64,
                extra={'console_only': True})         # shown in `docker logs` as is, never written to the log file (services/logs.py)
    return Login(username, d['password_hash'], None, True)


def generated_password():
    """The generated first-login password, while it's still the one in force and this process made it; else None."""
    return _generated if _generated and admin_login().generated else None


def must_change():
    """Whether the generated password is still the one in force, and has to be replaced: it was shown in the console, so it's for the first
    sign-in only. Not while the data folder can't be written: a new one couldn't be saved either. Asked on every page, so kept with auth_version."""
    auth_version()
    kept = _av
    return bool(kept and kept[2])


def warn_if_weak():
    """At start-up: a line in the log for a password in the environment that Settings wouldn't take. It still works: it's the operator's way in."""
    from services import demo
    login = admin_login()
    if login.env_password is not None and not demo.enabled() and password_problem(login.env_password, login.username):
        log.warning('APP_PASSWORD is short or easy to guess. Choose a longer one there, or in Settings → Address and login')


def common_hash(password):
    return hashlib.sha256(password.lower().encode()).digest()[:_COMMON_BYTES]


def _is_common(password):
    try:
        with open(COMMON_FILE, 'rb') as f:
            data = f.read()
    except OSError:
        log.warning('The list of common passwords is missing: %s', COMMON_FILE)
        return False
    h = common_hash(password)
    return any(data[i:i + _COMMON_BYTES] == h for i in range(0, len(data), _COMMON_BYTES))


def password_problem(password, username=''):
    """What is wrong with a password that someone chose, as a text for the page, or None. The length and the known ones are all that's asked:
    rules about capitals and digits only make people choose guessable ones. Nothing is sent anywhere to check it."""
    if len(password) < MIN_PASSWORD:
        return f'Choose a password of at least {MIN_PASSWORD} characters.'
    if len(password) > MAX_PASSWORD:
        return f'Choose a password of at most {MAX_PASSWORD} characters.'
    if _is_common(password):
        return 'Many people use that password, and it is in lists that attackers have. Choose a different one.'
    plain = ''.join(c for c in password.lower() if c.isalnum())
    for word in ('headwind', ''.join(c for c in (username or '').lower() if c.isalnum())):
        if word and plain.replace(word, '').strip('0123456789') == '':
            return 'That password is easy to guess, because it is only the name of the app or your username with numbers. Choose a different one.'
    return None


def check_password(password):
    login = admin_login()
    if login.password_hash:
        return check_password_hash(login.password_hash, password)
    return hmac.compare_digest(password.encode(), login.env_password.encode())


def check(username, password):
    ok_u = hmac.compare_digest(username.encode(), admin_login().username.encode())
    ok_p = check_password(password)      # checked whatever the username, so a wrong one takes as long
    return ok_u and ok_p


def clean_username(typed):
    """A username as typed in Settings or the setup wizard: anything but blank, with the spaces around it dropped. '' is none given."""
    return (typed or '').strip()


def username_from_name(name):
    """The username the setup wizard offers for an athlete's name: lower-case, with no spaces, only letters, digits, '.', '_' and '-', and
    accents taken off Latin letters so it's easy to type ("Zoë O'Brien" is zoeobrien; other scripts keep their marks). '' when nothing is
    left (a name of emoji or punctuation): the wizard asks for one then. static/js/setup.js (usernameFromName) does the same as it's typed."""
    import unicodedata
    out = []
    for c in unicodedata.normalize('NFKD', (name or '').lower()):
        if unicodedata.category(c).startswith('M'):
            if not (out and out[-1].isascii()):
                out.append(c)
        elif c.isalnum() or c in '._-':
            out.append(c)
    return unicodedata.normalize('NFC', ''.join(out)).strip('._-')


def save_login(username, password):
    """Persist changed login details: blank keeps the current one. Records the environment credentials in force, so
    the saved login keeps winning until the operator changes the environment. Raises OSError if it can't be written."""
    global _unsaved, _generated, _av
    _av = None
    cur = admin_login()
    if password:
        pw_hash = generate_password_hash(password)
    else:
        pw_hash = cur.password_hash or generate_password_hash(cur.env_password)
    d = {'username': username or cur.username, 'password_hash': pw_hash, 'env_sig': _env_sig()}
    if cur.generated and not password:
        d['generated'] = True
    if cur.totp:
        d['totp'], d['recovery'] = cur.totp, list(cur.recovery)
    _write_private(_login_file(), json.dumps(d))
    _unsaved = None
    if password:
        _generated = None


def second_step():
    """(the secret of the authenticator app, the hashes of the recovery codes): (None, ()) when the second step is off. A secret this server's
    key can't open (the key file is gone) is None with the recovery codes still there: the step stays on, and only those work."""
    login = admin_login()
    if not login.totp:
        return None, ()
    from services import vault
    return vault.unseal(login.totp), login.recovery


def set_second_step(secret, recovery=()):
    """Turn the second step on with this secret and these recovery codes' hashes, or off (None). The login is saved with it, so it goes when the
    operator changes the environment's login. Raises OSError if it can't be written."""
    global _av, _unsaved
    if not admin_login().password_hash:
        save_login(None, None)                      # the environment's login: from here on it's the saved one that counts
    d = dict(_saved_login())
    d.pop('totp', None)
    d.pop('recovery', None)
    if secret:
        from services import vault
        d['totp'], d['recovery'] = vault.seal(secret), list(recovery)
    _write_private(_login_file(), json.dumps(d))
    _av = _unsaved = None


def drop_recovery(used):
    """A recovery code that was used, off the list."""
    d = dict(_saved_login() or {})
    if used in (d.get('recovery') or ()):
        d['recovery'] = [r for r in d['recovery'] if r != used]
        _save(d)


def _av_key():
    """Everything auth_version depends on, cheaply: the login file's stat (another process may change it), the environment's
    credentials, the login kept in memory and the signing key. This process's own writes also clear the cache (_save, save_login),
    as a coarse file clock can give two writes in a row the same time and size."""
    from config import Config
    path = _login_file()
    try:
        st = os.stat(path)
        stat = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        stat = None
    return path, stat, os.environ.get('APP_USERNAME'), os.environ.get('APP_PASSWORD'), _unsaved, str(Config.SECRET_KEY)


def auth_version():
    """Changes whenever the login username/password changes, so existing sessions stop being valid. Built from the
    salted hash (or, for the environment's password, keyed with SECRET_KEY): it goes in the session cookie, which
    anyone holding it can read, so it mustn't be a quick hash of the password itself. Asked on every request, so it's kept
    until the login file or the environment changes, rather than read and hashed each time."""
    global _av
    if _av and _av[0] == _av_key():
        return _av[1]
    login = admin_login()
    av = _auth_version(login)
    _av = (_av_key(), av, login.generated and _unsaved is None)    # after: working it out may have written the file (a generated or upgraded login)
    return av


def _auth_version(login):
    if login.password_hash:
        return hashlib.sha256(f'{login.username}\0{login.password_hash}'.encode()).hexdigest()[:16]
    from config import Config
    return hmac.new(str(Config.SECRET_KEY).encode(), f'{login.username}\0{login.env_password}'.encode(),
                    hashlib.sha256).hexdigest()[:16]

