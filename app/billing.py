"""Subscription billing routes — provider-agnostic.

The concrete gateway (Paystack / Flutterwave) is selected via PAYMENT_PROVIDER
and implemented in app/payments/. Routes here own the provider-independent logic:
the duplicate-subscription guards, the DB state, and event mapping.

No card data touches this server.
"""
import logging
import threading
import time

from flask import (
    Blueprint, redirect, url_for, request, jsonify, flash, abort,
)
from flask_login import login_required, current_user

import config
from app.extensions import db, limiter, csrf
from app.models import User
from app.payments import get_provider, provider_name
from app.security import login_required_json

log = logging.getLogger("billing")

bp = Blueprint("billing", __name__, url_prefix="/billing")

# Per-user guard against opening multiple checkout sessions at once.
_pending_checkouts = {}   # user_id -> expiry epoch
_pending_lock = threading.Lock()
_CHECKOUT_LOCK_TTL = 15 * 60


def _has_pending_checkout(user_id):
    now = time.time()
    with _pending_lock:
        for uid in [u for u, exp in _pending_checkouts.items() if exp < now]:
            _pending_checkouts.pop(uid, None)
        return user_id in _pending_checkouts


def _set_pending(user_id):
    with _pending_lock:
        _pending_checkouts[user_id] = time.time() + _CHECKOUT_LOCK_TTL


def _clear_pending(user_id):
    with _pending_lock:
        _pending_checkouts.pop(user_id, None)


def _apply_active(user, info):
    """Mark the user active and record the provider's codes."""
    user.subscription_status = "active"
    user.payment_provider = provider_name()
    if info.get("customer_code"):
        user.provider_customer_code = info["customer_code"]
    if info.get("subscription_code"):
        user.provider_subscription_code = info["subscription_code"]
    if info.get("next_payment_date"):
        user.current_period_end = info["next_payment_date"]


@bp.route("/pricing")
def pricing():
    return redirect(url_for("main.index") + "#pricing")


@bp.route("/subscribe", methods=["POST"])
@login_required_json
@limiter.limit("6 per minute")
def subscribe():
    provider = get_provider()

    # Guard 1: already an active subscriber -> refuse a second subscription.
    if current_user.is_pro or current_user.subscription_status == "active":
        return jsonify(error="You already have an active Pro subscription."), 409

    # Guard 2: a checkout is already in flight for this user.
    if _has_pending_checkout(current_user.id):
        return jsonify(
            error="A checkout session is already open. Complete or cancel it first."
        ), 429

    if not provider.configured():
        return jsonify(error="Billing is not configured yet."), 503

    callback_url = config.BASE_URL.rstrip("/") + url_for("billing.callback")
    try:
        auth_url = provider.start_checkout(current_user, callback_url)
    except Exception as exc:
        log.error("Checkout init failed (%s): %s", provider_name(), exc)
        return jsonify(error="Could not start checkout. Please try again."), 502

    _set_pending(current_user.id)
    return jsonify(authorization_url=auth_url)


@bp.route("/callback")
@login_required
def callback():
    """Gateway redirects here after payment; verify, then rely on the webhook."""
    provider = get_provider()
    _clear_pending(current_user.id)

    try:
        info = provider.verify_reference(request.args)
    except Exception as exc:
        log.error("Verify failed (%s): %s", provider_name(), exc)
        flash("We could not verify your payment yet. It may take a moment.", "error")
        return redirect(url_for("main.index"))

    if info:
        _apply_active(current_user, info)
        db.session.commit()
        flash("Welcome to Pro! Enjoy unlimited transcription.", "success")
    else:
        flash("Payment was not completed.", "error")
    return redirect(url_for("main.index"))


@bp.route("/cancel", methods=["POST"])
@login_required_json
@limiter.limit("6 per minute")
def cancel():
    provider = get_provider()
    code = current_user.provider_subscription_code
    if not code:
        return jsonify(error="No active subscription to cancel."), 400
    try:
        provider.cancel_code(code)
    except Exception as exc:
        log.error("Cancel failed (%s): %s", provider_name(), exc)
        return jsonify(error="Could not cancel right now. Please try again."), 502

    # Keep access until the paid period ends; webhook will finalise.
    current_user.subscription_status = "non-renewing"
    db.session.commit()
    return jsonify(ok=True, message="Subscription will not renew.")


@bp.route("/webhook", methods=["POST"])
@csrf.exempt
@limiter.exempt
def webhook():
    provider = get_provider()
    parsed = provider.verify_webhook(request)
    if parsed is None:            # bad / missing signature
        abort(400)

    status_event, data = parsed
    if status_event == "ignore":
        return "", 200

    email = (data.get("email") or "").lower()
    user = User.query.filter_by(email=email).first() if email else None
    if not user:
        return "", 200

    if status_event == "active":
        _handle_activation(provider, user, data)
    elif status_event == "cancelled":
        user.subscription_status = "cancelled"
        db.session.commit()
    elif status_event == "non-renewing":
        user.subscription_status = "non-renewing"
        db.session.commit()
    elif status_event == "past_due":
        user.subscription_status = "past_due"
        db.session.commit()

    return "", 200


def _handle_activation(provider, user, data):
    # Guard 3: if a *different* subscription is activated while one is already
    # active, cancel the older one so the customer is never billed twice.
    new_code = data.get("subscription_code")
    old_code = user.provider_subscription_code
    if (user.subscription_status == "active" and old_code and new_code
            and new_code != old_code):
        try:
            provider.cancel_code(old_code)
            log.warning("Cancelled superseded subscription %s for user %s",
                        old_code, user.id)
        except Exception as exc:
            log.error("Failed to cancel duplicate subscription: %s", exc)

    _apply_active(user, data)
    db.session.commit()
