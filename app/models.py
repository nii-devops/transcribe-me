"""Database models.

Privacy note: the only personal data we persist is the user's name, email, and
Google ID (all required for login). Everything else is operational: subscription
state (managed by Paystack) and transcription usage counters. No card/payment
details are ever stored -- those live with the payment provider.
"""
from datetime import datetime, timezone

from flask_login import UserMixin

from app.extensions import db


def _utcnow():
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)

    # --- Personal data (the only PII we keep) ---
    google_id = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False, default="")

    # --- Authorization ---
    # Role is authoritative on the server and never trusted from the client.
    role = db.Column(db.String(16), nullable=False, default="user")  # user | admin

    # --- Subscription (state mirrored from the payment provider via webhooks) ---
    subscription_status = db.Column(db.String(24), nullable=False, default="free")
    # free | active | non-renewing | cancelled | past_due
    payment_provider = db.Column(db.String(24), nullable=True)  # paystack | flutterwave
    provider_customer_code = db.Column(db.String(64), nullable=True)
    provider_subscription_code = db.Column(db.String(64), nullable=True)
    current_period_end = db.Column(db.DateTime, nullable=True)

    # --- Free-tier usage quota ---
    free_seconds_used = db.Column(db.Integer, nullable=False, default=0)
    quota_period_start = db.Column(db.DateTime, nullable=False, default=_utcnow)

    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow)

    transcripts = db.relationship(
        "Transcript", backref="user", lazy=True, cascade="all, delete-orphan"
    )

    # ---- Helpers ----
    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_pro(self):
        """True only if the subscription is active and not past its period end."""
        if self.subscription_status not in {"active", "non-renewing"}:
            return False
        if self.current_period_end is None:
            return True
        end = self.current_period_end
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        return end >= _utcnow()

    def _maybe_reset_quota(self):
        """Reset the monthly free allowance if the calendar month has rolled over."""
        start = self.quota_period_start
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        now = _utcnow()
        if (now.year, now.month) != (start.year, start.month):
            self.free_seconds_used = 0
            self.quota_period_start = now

    def free_seconds_remaining(self, monthly_limit):
        self._maybe_reset_quota()
        return max(0, monthly_limit - self.free_seconds_used)


class Transcript(db.Model):
    """Ownership record for a generated transcript file (enforces access control).

    The filename is a random hash; content lives on disk. This row exists so a
    download can be authorised against its owner (prevents IDOR / horizontal
    privilege escalation).
    """
    __tablename__ = "transcripts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    filename = db.Column(db.String(255), unique=True, nullable=False, index=True)
    original_name = db.Column(db.String(255), nullable=False, default="")
    duration_seconds = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=_utcnow)
