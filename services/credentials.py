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
# one made for first login, and "old_av" after the upgrade from a plain password. password_hash is werkzeug's
# "scrypt:...$salt$hash" string, so a future User table can take username and password_hash over as they are.
Login = namedtuple('Login', 'username password_hash env_password generated old_av')
Login.__doc__ = ('The login in force: password_hash when it comes from .admin_login, else env_password (the environment\'s, '
                 'which is plain there anyway).')

MIN_PASSWORD = 10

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


def _old_av(username, password):
    """auth_version as it was while the password was kept plain."""
    return hashlib.sha256(f'{username}\0{password}'.encode()).hexdigest()[:16]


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
        d['old_av'] = generate_password_hash(_old_av(d.get('username') or _env_user(), pw))   # sessions from before stay signed in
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
            return Login(d.get('username') or env_user, d['password_hash'], None, bool(d.get('generated')), d.get('old_av'))
    if env_real:
        return Login(env_user, None, env_pw, False, None)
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
                '  The setup wizard then asks for your own username, and your own password if you like (or change it later under Settings);\n'
                '  this one stops working once you choose one. %s\n%s', '=' * 64, username, pw, kept, '=' * 64,
                extra={'console_only': True})         # shown in `docker logs` as is, never written to the log file (services/logs.py)
    return Login(username, d['password_hash'], None, True, None)


def generated_password():
    """The generated first-login password, while it's still the one in force and this process made it; else None."""
    return _generated if _generated and admin_login().generated else None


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
    _write_private(_login_file(), json.dumps(d))
    _unsaved = None
    if password:
        _generated = None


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
    av = _auth_version()
    _av = (_av_key(), av)          # after: working it out may have written the file (a generated or upgraded login)
    return av


def _auth_version():
    login = admin_login()
    if login.password_hash:
        return hashlib.sha256(f'{login.username}\0{login.password_hash}'.encode()).hexdigest()[:16]
    from config import Config
    return hmac.new(str(Config.SECRET_KEY).encode(), f'{login.username}\0{login.env_password}'.encode(),
                    hashlib.sha256).hexdigest()[:16]


def signed_in_before_hashing(av):
    """True when `av` is the session version a sign-in gave before passwords were hashed, for the login still in force,
    so check_login can move that session to the new version instead of signing it out."""
    if not av:
        return False
    login = admin_login()
    if login.password_hash:
        return bool(login.old_av) and check_password_hash(login.old_av, av)
    return hmac.compare_digest(av, _old_av(login.username, login.env_password))
