"""Shared Flask extension instances.

Kept in their own module so both the app factory and the blueprints can import
them without creating circular imports.
"""
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_wtf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from authlib.integrations.flask_client import OAuth

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()
oauth = OAuth()

# Rate limiter: default limits guard every route against brute-force/abuse.
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["300 per hour", "60 per minute"],
)

login_manager.login_view = "auth.login"
# "basic" (not "strong") so users on mobile networks with changing IPs are not
# silently logged out mid-session; the signed, HttpOnly session cookie still
# protects the identity.
login_manager.session_protection = "basic"
