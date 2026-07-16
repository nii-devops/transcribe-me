"""Pluggable payment providers.

Each provider module exposes the same interface so `billing.py` stays
provider-agnostic:

    configured() -> bool
    start_checkout(user, callback_url) -> str        # hosted-checkout URL
    verify_reference(args) -> dict | None            # normalised, or None
    verify_webhook(request) -> (status_event, dict) | None
    cancel_code(code) -> None

The normalised dict has keys: email, customer_code, subscription_code,
next_payment_date (datetime | None). `status_event` is one of
"active", "cancelled", "non-renewing", "past_due", or "ignore".
"""
import config
from app.payments import paystack, flutterwave

_PROVIDERS = {
    "paystack": paystack,
    "flutterwave": flutterwave,
}


def get_provider():
    """Return the active provider module (defaults to Flutterwave)."""
    return _PROVIDERS.get(config.PAYMENT_PROVIDER, flutterwave)


def provider_name():
    return config.PAYMENT_PROVIDER if config.PAYMENT_PROVIDER in _PROVIDERS else "flutterwave"
