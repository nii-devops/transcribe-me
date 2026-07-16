"""Access-control helpers: role/plan decorators and the single-use ad token.

Every authorization decision here is made on the server against the database.
Client-supplied role/plan values are never trusted.
"""
import threading
import time
from functools import wraps

from flask import jsonify
from flask_login import current_user
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

import config

_AD_SALT = "transcribeme-ad-gate"

# Nonces already spent, so an ad token cannot be replayed for multiple jobs.
_consumed_nonces = {}
_nonce_lock = threading.Lock()


def _serializer():
    return URLSafeTimedSerializer(config.SECRET_KEY, salt=_AD_SALT)


def login_required_json(view):
    """Like Flask-Login's login_required but returns 401 JSON for the API."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify(error="Authentication required.", login_required=True), 401
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify(error="Authentication required."), 401
        if not current_user.is_admin:
            return jsonify(error="Forbidden."), 403
        return view(*args, **kwargs)
    return wrapped


# ---- Ad-gate tokens ------------------------------------------------------

def issue_ad_token(user_id):
    """Issue a signed, single-use token proving the user watched the advert."""
    nonce = f"{user_id}:{time.time_ns()}"
    return _serializer().dumps({"uid": user_id, "n": nonce})


def consume_ad_token(token, user_id):
    """Validate and burn an ad token. Returns True only once per token."""
    try:
        data = _serializer().loads(token, max_age=config.AD_TOKEN_TTL_SECONDS)
    except (BadSignature, SignatureExpired):
        return False
    if data.get("uid") != user_id:
        return False

    nonce = data.get("n")
    now = time.time()
    with _nonce_lock:
        # Opportunistically drop expired nonces.
        for key in [k for k, exp in _consumed_nonces.items() if exp < now]:
            _consumed_nonces.pop(key, None)
        if nonce in _consumed_nonces:
            return False
        _consumed_nonces[nonce] = now + config.AD_TOKEN_TTL_SECONDS
    return True
