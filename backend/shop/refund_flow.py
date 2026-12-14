"""Refunds that cannot be lost or doubled.

Cancelling an order or completing a return only SAVES a Refund row, inside the same database transaction as the
cancellation. The call to Razorpay happens afterwards, outside every lock, and is retried with back-off until it works.
Each request carries our own reference, so a request whose answer was lost is checked at Razorpay before it is repeated.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Refund
from .notifications import notify, notify_admins_safely
from .refunds import RefundError, start_refund

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 6
BACKOFF = (timedelta(minutes=2), timedelta(minutes=10), timedelta(hours=1), timedelta(hours=6), timedelta(hours=24))
STUCK_AFTER = timedelta(minutes=10)   # a refund "sending" this long means the server stopped mid-request


def approval_required():
    """True when refunds to online payments must be approved by an admin before they go to Razorpay."""
    from adminpanel.models import PlatformSetting
    return PlatformSetting.load().online_refunds_need_approval


def refund_what(refund):
    """Plain-language list of what a refund is for, e.g. 'Red Shoes x1, Cap x2'."""
    return ", ".join(f"{i.name} x{i.quantity}" for i in refund.items.all()) or "the whole order"


def queue_refund(order, amount, *, kind, items=(), return_request=None, payment_id=""):
    """Record that `amount` must go back to the customer.

    By default the refund then WAITS for an admin to approve it (like a cash-on-delivery refund waits to be paid).
    With approval switched off in Settings it is sent to Razorpay as soon as the transaction commits.
    """
    # A payment that arrived for an already-cancelled order is always sent back automatically: the customer owes nothing.
    wait = kind != Refund.Kind.LATE_PAYMENT and approval_required()
    refund = Refund.objects.create(order=order, kind=kind, amount=Decimal(amount), payment_id=payment_id or (order.payment_reference or ""),
                                   return_request=return_request, status=Refund.Status.AWAITING_ADMIN if wait else Refund.Status.QUEUED)
    if items:
        refund.items.set(items)
    if wait:
        notify_admins_safely("info", "Online refund to approve",
                             f"Refund ₹{refund.amount} for order {order.code} ({refund_what(refund)}) is waiting for your approval.", "/admin/payments")
    else:
        transaction.on_commit(lambda pk=refund.pk: process_refund(pk))
    return refund


def approve_refund(refund_id, admin):
    """Admin approves a waiting online refund and it is sent to Razorpay now."""
    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        if refund.status != Refund.Status.AWAITING_ADMIN:
            raise ValueError("This refund is not waiting for approval.")
        refund.status, refund.approved_by, refund.approved_at = Refund.Status.QUEUED, admin, timezone.now()
        refund.next_attempt_at = timezone.now()
        refund.save(update_fields=["status", "approved_by", "approved_at", "next_attempt_at", "updated_at"])
    try:
        notify(refund.order.user, "order", "Your refund was approved", f"₹{refund.amount} for order {refund.order.code} is on its way to your original payment method.", "/orders")
    except Exception:  # noqa: BLE001
        logger.exception("Could not tell the customer about refund %s", refund.pk)
    return process_refund(refund_id) or Refund.objects.get(pk=refund_id)


def _claim(refund_id, *, allow_stuck=True):
    """Take the refund for sending, or return None if someone else already has it or it is done."""
    now = timezone.now()
    with transaction.atomic():
        refund = Refund.objects.select_for_update().filter(pk=refund_id).first()
        if refund is None:
            return None
        stuck = allow_stuck and refund.status == Refund.Status.SENDING and now - refund.updated_at > STUCK_AFTER
        if refund.status not in (Refund.Status.QUEUED, Refund.Status.FAILED) and not stuck:
            return None
        if refund.status != Refund.Status.SENDING and refund.next_attempt_at > now:
            return None
        refund.status = Refund.Status.SENDING
        refund.attempts += 1
        refund.save(update_fields=["status", "attempts", "updated_at"])
        return refund


import re

UPI_RE = re.compile(r"^[A-Za-z0-9.\-_]{2,64}@[A-Za-z]{2,32}$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def clean_payout(data):
    """Validate where a customer wants a cash-on-delivery refund sent. Returns (method, details) or raises ValueError."""
    method = str(data.get("method") or "").lower()
    if method == "upi":
        upi = str(data.get("upi_id") or "").strip()
        if not UPI_RE.match(upi):
            raise ValueError("Enter a valid UPI ID, for example name@okbank.")
        return "upi", upi
    if method == "bank":
        name = " ".join(str(data.get("account_name") or "").split())
        number = str(data.get("account_number") or "").replace(" ", "")
        ifsc = str(data.get("ifsc") or "").strip().upper()
        if not (2 <= len(name) <= 60):
            raise ValueError("Enter the account holder's name.")
        if not (number.isdigit() and 9 <= len(number) <= 18):
            raise ValueError("Enter a valid account number (9 to 18 digits).")
        if not IFSC_RE.match(ifsc):
            raise ValueError("Enter a valid IFSC code, for example HDFC0001234.")
        return "bank", f"{name} | A/C {number} | IFSC {ifsc}"
    raise ValueError("Choose UPI or bank transfer.")


def mask_payout(method, details):
    """Safe to show to the customer and to staff who cannot pay: the last few characters only."""
    if not details:
        return ""
    if method == "upi":
        name, _, bank = details.partition("@")
        return f"{name[:2]}***@{bank}"
    for part in details.split("|"):
        if "A/C" in part:
            return "A/C ****" + part.replace("A/C", "").strip()[-4:]
    return "Bank account"


def make_manual_refund(order, amount, *, item, return_request):
    """Cash-on-delivery return: SmartCart collected the cash, so SmartCart pays it back by UPI or bank transfer.

    No gateway is involved. The refund waits for the customer's payout details, then for an admin to pay it.
    """
    has_details = bool(return_request.payout_details)
    refund = Refund.objects.create(
        order=order, kind=Refund.Kind.RETURN, amount=Decimal(amount), method="manual", return_request=return_request,
        status=Refund.Status.TO_PAY if has_details else Refund.Status.AWAITING_DETAILS,
        payout_method=return_request.payout_method, payout_details=return_request.payout_details)
    refund.items.set([item])
    if has_details:
        notify_admins_safely("info", "COD refund to pay", f"Pay ₹{refund.amount} to the customer for order {order.code} (cash on delivery return).", "/admin/payments")
    else:
        notify(order.user, "return", "Where should we send your refund?",
               f"Add your UPI ID or bank details so we can send your ₹{refund.amount} refund for order {order.code}.", "/returns")
    return refund


def set_payout_details(return_request, method, details):
    """The customer says where to send a cash-on-delivery refund. Moves any waiting refund on to 'ready to pay'."""
    return_request.payout_method, return_request.payout_details = method, details
    return_request.save(update_fields=["payout_method", "payout_details", "updated_at"])
    for refund in Refund.objects.select_for_update().filter(return_request=return_request, method="manual", status=Refund.Status.AWAITING_DETAILS):
        refund.payout_method, refund.payout_details, refund.status = method, details, Refund.Status.TO_PAY
        refund.save(update_fields=["payout_method", "payout_details", "status", "updated_at"])
        notify_admins_safely("info", "COD refund to pay", f"Pay ₹{refund.amount} to the customer for order {refund.order.code} (cash on delivery return).", "/admin/payments")


def remind_cod_refunds(now=None, after=timedelta(days=2)):
    """Job: ask customers who have not said where to send their refund, once."""
    now = now or timezone.now()
    due = Refund.objects.filter(method="manual", status=Refund.Status.AWAITING_DETAILS, reminded_at__isnull=True, created_at__lte=now - after).select_related("order__user")
    count = 0
    for refund in due:
        notify(refund.order.user, "return", "We still need your refund details",
               f"Add your UPI ID or bank details so we can send your ₹{refund.amount} refund for order {refund.order.code}.", "/returns")
        refund.reminded_at = now
        refund.save(update_fields=["reminded_at", "updated_at"])
        count += 1
    return count


def process_refund(refund_id):
    """Send one refund to the gateway. Safe to call any number of times: it does nothing unless the refund is due."""
    refund = _claim(refund_id)
    if refund is None:
        return None
    try:
        gateway_id = start_refund(refund.order, refund.amount, {"order": refund.order.code, "kind": refund.kind},
                                  payment_id=refund.payment_id, ref=refund.reference)
    except RefundError as exc:
        return _failed(refund.pk, str(exc))
    except Exception as exc:  # noqa: BLE001 - never leave a refund stuck in "sending" because of a surprise
        logger.exception("Unexpected error sending refund %s", refund.pk)
        return _failed(refund.pk, f"{type(exc).__name__}: {exc}")
    return _sent(refund.pk, gateway_id)


def _sent(refund_id, gateway_id):
    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        refund.status = Refund.Status.PROCESSED
        refund.gateway_refund_id = gateway_id
        refund.simulated = str(gateway_id).startswith(("test_refund_sim_", "already_refunded_"))
        refund.last_error = ""
        refund.processed_at = timezone.now()
        refund.save(update_fields=["status", "gateway_refund_id", "simulated", "last_error", "processed_at", "updated_at"])
        for item in refund.items.all():
            item.refund_reference = gateway_id
            item.save(update_fields=["refund_reference"])
        if refund.return_request_id:
            refund.return_request.refund_reference = gateway_id
            refund.return_request.save(update_fields=["refund_reference"])
    return refund


def _failed(refund_id, message):
    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        refund.last_error = message[:300]
        if refund.attempts >= MAX_ATTEMPTS:
            refund.status = Refund.Status.NEEDS_ATTENTION
            refund.save(update_fields=["status", "last_error", "updated_at"])
            needs_attention(refund)
        else:
            refund.status = Refund.Status.FAILED
            refund.next_attempt_at = timezone.now() + BACKOFF[min(refund.attempts - 1, len(BACKOFF) - 1)]
            refund.save(update_fields=["status", "last_error", "next_attempt_at", "updated_at"])
    return refund


def needs_attention(refund):
    """A refund that automatic retries could not fix: an admin has to look at it."""
    notify_admins_safely("info", "Refund needs attention", f"Refund of ₹{refund.amount} for order {refund.order.code} failed: {refund.last_error}", "/admin/payments")
    try:
        notify(refund.order.user, "order", "Your refund is delayed",
               f"We're sorting out your ₹{refund.amount} refund for order {refund.order.code}. You don't need to do anything.", "/orders")
    except Exception:  # noqa: BLE001
        logger.exception("Could not tell the customer about refund %s", refund.pk)


def process_due_refunds(limit=50):
    """Job: send refunds that are queued, whose retry time has come, or that were left half-sent."""
    now = timezone.now()
    due = list(Refund.objects.filter(status__in=(Refund.Status.QUEUED, Refund.Status.FAILED), next_attempt_at__lte=now).values_list("pk", flat=True)[:limit])
    stuck = list(Refund.objects.filter(status=Refund.Status.SENDING, updated_at__lt=now - STUCK_AFTER).values_list("pk", flat=True)[:limit])
    done = 0
    for pk in due + stuck:
        result = process_refund(pk)
        done += bool(result and result.status == Refund.Status.PROCESSED)
    return {"tried": len(due) + len(stuck), "sent": done}


def retry_now(refund_id):
    """Admin: try a failed or stuck refund again straight away."""
    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        if refund.status == Refund.Status.PROCESSED:
            raise ValueError("This refund was already sent.")
        if refund.method == "manual":
            raise ValueError("This is a cash-on-delivery refund: pay it yourself and use 'Mark as paid'.")
        refund.status = Refund.Status.FAILED
        refund.next_attempt_at = timezone.now()
        refund.attempts = min(refund.attempts, MAX_ATTEMPTS - 1)
        refund.save(update_fields=["status", "next_attempt_at", "attempts", "updated_at"])
    return process_refund(refund_id)


def mark_done_manually(refund_id, reference):
    """Admin: the money was returned outside the gateway (bank transfer, Razorpay dashboard). Stop retrying."""
    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        if refund.status == Refund.Status.PROCESSED:
            raise ValueError("This refund was already sent.")
        if refund.status == Refund.Status.AWAITING_DETAILS:
            raise ValueError("The customer hasn't said where to send the money yet.")
        refund = _sent_locked(refund, f"manual:{reference}"[:120])
        if refund.method != "manual" and not refund.approved_at:
            refund.approved_at = timezone.now()
            refund.save(update_fields=["approved_at"])
        if refund.method == "manual":
            where = "your UPI ID" if refund.payout_method == "upi" else "your bank account"
            notify(refund.order.user, "return", "Your refund has been sent", f"₹{refund.amount} was sent to {where}. Reference: {reference}.", "/returns")
        return refund


def _sent_locked(refund, gateway_id):
    refund.status = Refund.Status.PROCESSED
    refund.gateway_refund_id = gateway_id
    refund.last_error = ""
    refund.processed_at = timezone.now()
    refund.save(update_fields=["status", "gateway_refund_id", "last_error", "processed_at", "updated_at"])
    for item in refund.items.all():
        item.refund_reference = gateway_id
        item.save(update_fields=["refund_reference"])
    if refund.return_request_id:
        refund.return_request.refund_reference = gateway_id
        refund.return_request.save(update_fields=["refund_reference"])
    return refund


def gateway_refund_event(gateway_refund_id, failed, reason=""):
    """Razorpay's `refund.processed` / `refund.failed` webhook for a refund we sent."""
    with transaction.atomic():
        refund = Refund.objects.select_for_update().filter(gateway_refund_id=gateway_refund_id).first()
        if refund is None:
            return "unknown-refund"
        if failed:
            refund.status = Refund.Status.NEEDS_ATTENTION
            refund.last_error = (reason or "Razorpay reported the refund as failed.")[:300]
            refund.save(update_fields=["status", "last_error", "updated_at"])
            needs_attention(refund)
            return "refund-failed"
        if refund.status != Refund.Status.PROCESSED:
            refund.status = Refund.Status.PROCESSED
            refund.processed_at = refund.processed_at or timezone.now()
            refund.save(update_fields=["status", "processed_at", "updated_at"])
        return "refund-processed"
