"""Google OAuth 2.0 / OpenID Connect authentication.

We use Authlib, which handles the CSRF `state` parameter and OIDC `nonce`
automatically. No passwords exist, so there is nothing to brute-force; the login
endpoint is still rate-limited as defence in depth.
"""
import logging

from flask import Blueprint, redirect, url_for, session, flash
from flask_login import login_user, logout_user, login_required

import config
from app.extensions import db, oauth, limiter
from app.models import User

log = logging.getLogger("auth")

bp = Blueprint("auth", __name__, url_prefix="/auth")


def init_oauth(app):
    """Register the Google provider if credentials are configured."""
    if config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET:
        oauth.register(
            name="google",
            client_id=config.GOOGLE_CLIENT_ID,
            client_secret=config.GOOGLE_CLIENT_SECRET,
            server_metadata_url=config.GOOGLE_DISCOVERY_URL,
            client_kwargs={"scope": "openid email profile"},
        )
    else:
        log.warning("Google OAuth is not configured; login will be unavailable.")


@bp.route("/login")
@limiter.limit("10 per minute")
def login():
    if not (config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET):
        flash(
            "Google sign-in is not configured yet. Add GOOGLE_CLIENT_ID and "
            "GOOGLE_CLIENT_SECRET to your .env file (see README).", "error",
        )
        return redirect(url_for("main.index"))
    redirect_uri = config.BASE_URL.rstrip("/") + url_for("auth.callback")
    return oauth.google.authorize_redirect(redirect_uri)


@bp.route("/callback")
@limiter.limit("10 per minute")
def callback():
    try:
        token = oauth.google.authorize_access_token()
    except Exception as exc:  # invalid state, denied consent, etc.
        log.warning("OAuth callback failed: %s", exc)
        flash("Sign-in failed or was cancelled.", "error")
        return redirect(url_for("main.index"))

    info = token.get("userinfo") or {}
    google_id = info.get("sub")
    email = (info.get("email") or "").lower()

    # Require a verified email address.
    if not google_id or not email or not info.get("email_verified", False):
        flash("Your Google account did not provide a verified email.", "error")
        return redirect(url_for("main.index"))

    user = User.query.filter_by(google_id=google_id).first()
    if user is None:
        user = User(
            google_id=google_id,
            email=email,
            name=info.get("name", ""),
            role="admin" if email in config.ADMIN_EMAILS else "user",
        )
        db.session.add(user)
    else:
        # Keep name/email fresh; never let the client change role/plan here.
        user.email = email
        user.name = info.get("name", user.name)
        if email in config.ADMIN_EMAILS and user.role != "admin":
            user.role = "admin"
    db.session.commit()

    login_user(user, remember=True)
    session.permanent = True
    return redirect(url_for("main.index"))


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("main.index"))
