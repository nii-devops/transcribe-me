"""Flutterwave payment provider (multi-currency / USD, worldwide).

Subscription flow:
  1. Create a monthly *Payment Plan* in the Flutterwave dashboard -> numeric ID.
  2. start_checkout() initialises a payment that references that plan; Flutterwave
     hosts the checkout and, on success, creates a recurring subscription.
  3. Flutterwave redirects to our callback (?status&tx_ref&transaction_id) which we
     verify server-side, and also POSTs webhooks (verified via the secret hash).
"""
import hmac
import logging
import uuid
from datetime import datetime, timedelta, timezone

import requests

import config

log = logging.getLogger("payments.flutterwave")


def configured():
    return bool(config.FLW_SECRET_KEY and config.FLW_PLAN_ID)


def _api(method, path, payload=None):
    url = config.FLW_API_BASE + path
    headers = {
        "Authorization": f"Bearer {config.FLW_SECRET_KEY}",
        "Content-Type": "application/json",
    }
    resp = requests.request(method, url, json=payload, headers=headers, timeout=20)
    resp.raise_for_status()
    return resp.json()


def start_checkout(user, callback_url):
    tx_ref = f"tm-{user.id}-{uuid.uuid4().hex[:12]}"
    body = {
        "tx_ref": tx_ref,
        "amount": config.pro_price_major(),   # Flutterwave uses major units
        "currency": config.PRO_CURRENCY,
        "redirect_url": callback_url,
        "payment_plan": config.FLW_PLAN_ID,
        "customer": {"email": user.email, "name": user.name or user.email},
        "customizations": {"title": "TranscribeMe Pro"},
        "meta": {"user_id": user.id},
    }
    data = _api("POST", "/payments", body)
    link = data.get("data", {}).get("link")
    if not link:
        raise RuntimeError("Flutterwave did not return a payment link.")
    return link


def _find_active_subscription(email):
    """Best-effort lookup of a customer's active subscription id."""
    if not email:
        return None, None
    try:
        data = _api("GET", f"/subscriptions?email={email}")
        for sub in data.get("data", []) or []:
            if str(sub.get("status", "")).lower() == "active":
                return str(sub.get("id")), sub
    except Exception as exc:
        log.warning("Could not list Flutterwave subscriptions: %s", exc)
    return None, None


def _normalize(txn):
    cust = txn.get("customer", {}) or {}
    email = (cust.get("email") or "").lower()
    sub_id, sub = _find_active_subscription(email)

    when = None
    if sub and sub.get("next_due"):
        try:
            when = datetime.fromisoformat(str(sub["next_due"]).replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            pass
    if when is None:  # fall back to ~one month out
        when = datetime.now(timezone.utc) + timedelta(days=31)

    return {
        "email": email,
        "customer_code": str(cust.get("id")) if cust.get("id") else None,
        "subscription_code": sub_id,
        "next_payment_date": when,
    }


def verify_reference(args):
    # Redirect: ?status=successful&tx_ref=...&transaction_id=...
    status = (args.get("status") or "").lower()
    txn_id = args.get("transaction_id")
    if status not in ("successful", "completed") or not txn_id:
        return None
    data = _api("GET", f"/transactions/{txn_id}/verify")
    d = data.get("data", {})
    amount_ok = float(d.get("amount", 0)) >= config.pro_price_major() - 0.01
    currency_ok = str(d.get("currency", "")).upper() == config.PRO_CURRENCY.upper()
    if d.get("status") == "successful" and amount_ok and currency_ok:
        return _normalize(d)
    return None


def verify_webhook(request):
    # Flutterwave sends the configured secret hash in the 'verif-hash' header.
    received = request.headers.get("verif-hash", "")
    if not config.FLW_SECRET_HASH or not hmac.compare_digest(received, config.FLW_SECRET_HASH):
        return None

    payload = request.get_json(silent=True) or {}
    event = str(payload.get("event", "")).lower()
    data = payload.get("data", {}) or {}

    if event == "charge.completed" and str(data.get("status", "")).lower() == "successful":
        return ("active", _normalize(data))
    if "subscription" in event and ("cancel" in event or "deactiv" in event):
        cust = data.get("customer", {}) or {}
        email = (cust.get("email") or data.get("customer_email", "") or "").lower()
        return ("cancelled", {
            "email": email, "customer_code": None,
            "subscription_code": None, "next_payment_date": None,
        })
    return ("ignore", {})


def cancel_code(code):
    _api("PUT", f"/subscriptions/{code}/cancel")
