"""Paystack payment provider (GHS / Mobile Money, local)."""
import hashlib
import hmac
import logging
from datetime import datetime

import requests

import config

log = logging.getLogger("payments.paystack")

# Paystack event -> our normalised subscription status.
_EVENT_MAP = {
    "subscription.create": "active",
    "charge.success": "active",
    "invoice.update": "active",
    "subscription.disable": "cancelled",
    "subscription.not_renew": "non-renewing",
    "invoice.payment_failed": "past_due",
}


def configured():
    return bool(config.PAYSTACK_SECRET_KEY and config.PAYSTACK_PLAN_CODE)


def _api(method, path, payload=None):
    url = config.PAYSTACK_API_BASE + path
    headers = {
        "Authorization": f"Bearer {config.PAYSTACK_SECRET_KEY}",
        "Content-Type": "application/json",
    }
    resp = requests.request(method, url, json=payload, headers=headers, timeout=20)
    resp.raise_for_status()
    return resp.json()


def _normalize(data):
    cust = data.get("customer", {}) or {}
    nd = data.get("next_payment_date") or (data.get("subscription", {}) or {}).get("next_payment_date")
    when = None
    if nd:
        try:
            when = datetime.fromisoformat(str(nd).replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            pass
    return {
        "email": (cust.get("email") or "").lower(),
        "customer_code": cust.get("customer_code"),
        "subscription_code": data.get("subscription_code"),
        "next_payment_date": when,
    }


def start_checkout(user, callback_url):
    data = _api("POST", "/transaction/initialize", {
        "email": user.email,
        "amount": config.PRO_PRICE_MINOR,
        "currency": config.PRO_CURRENCY,
        "plan": config.PAYSTACK_PLAN_CODE,
        "callback_url": callback_url,
        "metadata": {"user_id": user.id},
    })
    url = data.get("data", {}).get("authorization_url")
    if not url:
        raise RuntimeError("Paystack did not return an authorization URL.")
    return url


def verify_reference(args):
    reference = args.get("reference", "")
    if not reference:
        return None
    data = _api("GET", f"/transaction/verify/{reference}")
    d = data.get("data", {})
    if d.get("status") == "success":
        return _normalize(d)
    return None


def verify_webhook(request):
    signature = request.headers.get("x-paystack-signature", "")
    raw = request.get_data()
    if not config.PAYSTACK_SECRET_KEY:
        return None
    expected = hmac.new(config.PAYSTACK_SECRET_KEY.encode(), raw, hashlib.sha512).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    event = request.get_json(silent=True) or {}
    status_event = _EVENT_MAP.get(event.get("event", ""))
    if not status_event:
        return ("ignore", {})
    return (status_event, _normalize(event.get("data", {})))


def cancel_code(code):
    sub = _api("GET", f"/subscription/{code}")
    token = sub.get("data", {}).get("email_token")
    _api("POST", "/subscription/disable", {"code": code, "token": token})
