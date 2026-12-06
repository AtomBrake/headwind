import os
from dotenv import load_dotenv

from services.credentials import instance_id, secret_key

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# HEADWIND_ENV points a second instance (same code, own data) at its own env file; default is ./.env
ENV_FILE = os.environ.get('HEADWIND_ENV') or os.path.join(BASE_DIR, '.env')
load_dotenv(ENV_FILE, override=True)


_DATABASE = os.environ.get('DATABASE_URL', os.path.join(BASE_DIR, 'bike.db'))


class Config:
    DATABASE = _DATABASE
    SECRET_KEY = secret_key(os.environ.get('SECRET_KEY', ''), _DATABASE)
    APP_URL = os.environ.get('APP_URL', 'http://localhost:5000')
    MAX_CONTENT_LENGTH  = 2 * 1024 * 1024 * 1024  # 2 GB — for large Strava-export zips (import only, no live API)
    # Not Flask's "session": a browser sends one host's cookies to every port on it, so two Headwinds at :5001 and :5002 would each sign the
    # other out. headwind_<instance id> is this Headwind's own, the same across restarts and workers (services/credentials.instance_id).
    SESSION_COOKIE_NAME      = 'headwind_' + instance_id(SECRET_KEY)
    SESSION_COOKIE_HTTPONLY  = True
    SESSION_COOKIE_SAMESITE  = 'Lax'
    SESSION_COOKIE_SECURE    = os.environ.get('SESSION_COOKIE_SECURE', 'false').lower() == 'true'
