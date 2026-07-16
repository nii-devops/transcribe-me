"""Application factory for the TranscribeMe Flask app.

Usage:
    from app import create_app
    app = create_app()
"""
import datetime
import logging
import os
import secrets

from flask import Flask, g

import config
from app.extensions import db, login_manager, csrf, limiter, oauth


def create_app():
    logging.basicConfig(level=logging.INFO)

    app = Flask(__name__)
    app.config.from_object(config)
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH
    app.config["PERMANENT_SESSION_LIFETIME"] = datetime.timedelta(
        seconds=config.PERMANENT_SESSION_LIFETIME
    )

    os.makedirs(config.UPLOAD_DIR, exist_ok=True)
    os.makedirs(config.TRANSCRIPT_DIR, exist_ok=True)

    # --- Extensions ---
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)          # CSRF protection on all state-changing forms
    limiter.init_app(app)       # brute-force / abuse rate limiting
    oauth.init_app(app)

    from app.models import User

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from app.auth import init_oauth
    init_oauth(app)

    # --- Blueprints ---
    from app.routes import bp as main_bp
    from app.auth import bp as auth_bp
    from app.billing import bp as billing_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(billing_bp)

    # --- Per-request CSP nonce for inline <script> tags ---
    @app.before_request
    def _set_csp_nonce():
        g.csp_nonce = secrets.token_urlsafe(16)

    @app.context_processor
    def _inject_csp_nonce():
        return {"csp_nonce": getattr(g, "csp_nonce", "")}

    # --- Security headers (defence in depth) ---
    @app.after_request
    def set_security_headers(resp):
        nonce = getattr(g, "csp_nonce", "")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data:; "
            "media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; "
            f"script-src 'self' 'nonce-{nonce}'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self' https://checkout.paystack.com https://checkout.flutterwave.com"
        )
        if config.PRODUCTION:
            resp.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return resp

    # --- Database & scheduler ---
    with app.app_context():
        db.create_all()

    from app import cleanup
    cleanup.start_scheduler(app)

    return app
