"""Turning "Razorpay says money arrived" into the right thing, no matter which door it came through.

The customer's browser, the QR status check, and Razorpay's webhook can all report the same payment, in any order and
more than once. They all call settle_payment(), so the outcome is the same every time:

* normal order      -> marked paid once, sellers and customer notified once
* order was cancelled/expired before the money arrived -> the money is refunded automatically and admins are told
* amount does not match -> nothing is confirmed, admins are told
"""
import hashlib
import hmac
import json
import logging
import os

from django.db import transaction

from users.audit import log_action

from .models import Order, Refund, WebhookEvent
from .notifications import notify, notify_admins_safely
from .refund_flow import gateway_refund_event, queue_refund

logger = logging.getLogger(__name__)

PAID, ALREADY_PAID, REFUNDED_LATE, MISMATCH = "paid", "already_paid", "refunded_late", "mismatch"


def gateway_client():
    """A Razorpay client, or None when no keys are configured."""
    key_id, key_secret = os.environ.get("RAZORPAY_KEY_ID", ""), os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not key_id or not key_secret:
        return None
    import razorpay
    return razorpay.Client(auth=(key_id, key_secret))


def captured_payment_for(order, client=None):
    """Ask Razorpay whether this order has a captured payment of the right amount. Returns its payment id, or None.

    Raises on a gateway error, so callers can tell "no payment" from "could not check".
    """
    client = client or gateway_client()
    if client is None or not order.razorpay_order_id:
        return None
    for p in (client.order.payments(order.razorpay_order_id).get("items") or []):
        if p.get("status") == "captured" and int(p.get("amount", -1)) == int(order.total * 100) and p.get("currency", "INR") == "INR":
            return p.get("id")
    return None


def settle_payment(order, payment_id, *, amount_paise, currency="INR", source="verify"):
    """Apply a captured payment to an order. The caller must hold `select_for_update` on `order`, inside a transaction."""
    from .views import finalize_online_payment  # imported here: views imports this module

    if order.payment_status == "paid":
        return ALREADY_PAID
    if int(amount_paise) != int(order.total * 100) or currency != "INR":
        log_action(None, "payment.amount_mismatch", order, order=order.code, payment_id=payment_id, source=source,
                   got=int(amount_paise), expected=int(order.total * 100))
        notify_admins_safely("info", "Payment amount mismatch",
                             f"Razorpay payment {payment_id} for order {order.code} is not the order amount. Check it in the Razorpay dashboard.", "/admin/payments")
        return MISMATCH
    if not order.items.exclude(status="cancelled").exists():
        # The order was cancelled (by the customer, or because payment took too long) before the money arrived.
        order.payment_status = "paid"
        order.payment_reference = payment_id
        order.save(update_fields=["payment_status", "payment_reference"])
        queue_refund(order, order.total, kind=Refund.Kind.LATE_PAYMENT, payment_id=payment_id)
        log_action(None, "payment.captured_on_cancelled", order, order=order.code, payment_id=payment_id, source=source)
        notify_admins_safely("info", "Late payment refunded automatically",
                             f"Order {order.code} was cancelled before its payment arrived. ₹{order.total} is being refunded to the customer.", "/admin/payments")
        try:
            notify(order.user, "order", "Payment will be refunded",
                   f"Order {order.code} had already been cancelled when your payment arrived, so ₹{order.total} is being refunded to your original payment method.", "/orders")
        except Exception:  # noqa: BLE001
            logger.exception("Could not tell the customer about the late payment on %s", order.code)
        return REFUNDED_LATE
    finalize_online_payment(order, payment_id)
    return PAID


# ---------------------------------------------------------------- webhook

def verify_signature(body: bytes, signature: str) -> bool:
    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    if not secret or not signature:
        return False
    return hmac.compare_digest(hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(), signature)


def handle_webhook(payload, event_id):
    """Process one verified webhook. Returns a short outcome string. Raises on a real failure so Razorpay retries it."""
    event = payload.get("event", "")
    body = payload.get("payload") or {}
    pay = (body.get("payment") or {}).get("entity") or {}
    ref = (body.get("refund") or {}).get("entity") or {}
    ord_entity = (body.get("order") or {}).get("entity") or {}

    if event in ("payment.captured", "order.paid"):
        gateway_order_id = pay.get("order_id") or ord_entity.get("id")
        payment_id = pay.get("id")
        if not gateway_order_id or not payment_id:
            return "ignored"
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(razorpay_order_id=gateway_order_id, payment_method__in=["razorpay", "upi_qr"]).first()
            if order is None:
                return "unknown-order"
            if pay.get("status") not in (None, "captured"):
                return "not-captured"
            return settle_payment(order, payment_id, amount_paise=pay.get("amount", -1), currency=pay.get("currency", "INR"), source="webhook")
    if event == "payment.failed":
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(razorpay_order_id=pay.get("order_id"), payment_method__in=["razorpay", "upi_qr"]).first()
            if order is None:
                return "unknown-order"
            if order.payment_status != "paid":
                order.payment_status = "failed"
                order.save(update_fields=["payment_status"])
            return "recorded"
    if event in ("refund.processed", "refund.failed"):
        return gateway_refund_event(ref.get("id"), failed=event == "refund.failed", reason=ref.get("error_description", ""))
    return "ignored"


def process_webhook_request(raw_body: bytes, signature: str, event_id: str):
    """(status_code, json) for a webhook request. Repeated deliveries are answered without being applied twice."""
    if not os.environ.get("RAZORPAY_WEBHOOK_SECRET", ""):
        return 503, {"message": "Webhook is not configured."}
    if not verify_signature(raw_body, signature):
        return 400, {"message": "Invalid signature."}
    try:
        payload = json.loads(raw_body or b"{}")
    except ValueError:
        return 400, {"message": "Invalid payload."}
    event = str(payload.get("event", ""))[:60]
    # Razorpay sends a unique id with every event; fall back to a hash so a repeat is still recognised.
    event_id = (event_id or hashlib.sha256(raw_body).hexdigest())[:120]
    record, created = WebhookEvent.objects.get_or_create(event_id=event_id, defaults={"event": event})
    if not created and record.outcome and not record.error:
        return 200, {"status": "duplicate"}
    try:
        outcome = handle_webhook(payload, event_id)
    except Exception as exc:  # noqa: BLE001 - answer 500 so Razorpay retries instead of dropping the payment
        logger.exception("Webhook %s failed", event)
        WebhookEvent.objects.filter(pk=record.pk).update(error=f"{type(exc).__name__}: {exc}"[:300])
        return 500, {"message": "Could not process the webhook; it will be retried."}
    WebhookEvent.objects.filter(pk=record.pk).update(outcome=str(outcome)[:40], error="")
    return 200, {"status": outcome}
