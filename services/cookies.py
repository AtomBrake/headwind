"""Headwind's cookies over HTTPS and over plain HTTP. Over HTTPS they are Secure and have the __Host- prefix, so the browser never sends them
over HTTP and no other site on the domain can set them. Over plain HTTP, on a home network, a browser refuses a cookie like that, so there
they have the plain name. A request is HTTPS when it came so, or a trusted proxy says that it did (services/trusted_proxy.py)."""
from flask import current_app, has_request_context, request
from flask.sessions import SecureCookieSessionInterface


def secure():
    return bool(current_app.config['SESSION_COOKIE_SECURE']) or (has_request_context() and request.is_secure)


def name(plain):
    return '__Host-' + plain if has_request_context() and request.is_secure else plain


class SessionInterface(SecureCookieSessionInterface):
    def get_cookie_name(self, app):
        return name(super().get_cookie_name(app))

    def get_cookie_secure(self, app):
        return secure()

    def get_cookie_domain(self, app):
        return None

    def get_cookie_path(self, app):
        return '/'
