"""Background jobs. Run them all with `python manage.py run_jobs` (a cron job every 5 minutes), or by calling
POST /api/internal/run-jobs/ with the JOBS_TOKEN header from any free cron pinger.

Every job is safe to run twice at once or to skip a run: each one only touches rows that are due, under row locks.
"""
import hmac
import logging
import os
from datetime import timedelta

from django.core.management import call_command
from django.db import transaction
from shop.dblocks import lock_rows
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .cancellation import ABANDONED_ORDER_EXPIRY, cancel_items, expiry_for
from .email_notifications import schedule_order_notification
from .models import JobRun, Order
from .notifications import notify
from .payment_flow import captured_payment_for, gateway_client, settle_payment
from .refund_flow import process_due_refunds, remind_cod_refunds

logger = logging.getLogger(__name__)
ONLINE = ("razorpay", "upi_qr")


def expire_abandoned_orders(now=None, limit=100):
    """Cancel online orders that were never paid, so their stock and coupon go back on sale.

    Before cancelling, Razorpay is asked whether the money actually arrived (the customer may have paid and closed the
    tab). If we cannot ask, the order is left alone until the next run.
    """
    now = now or timezone.now()
    ids = list(Order.objects.filter(payment_method__in=ONLINE, payment_status__in=("pending", "failed"), created_at__lt=now - ABANDONED_ORDER_EXPIRY)
               .filter(items__status="pending")
               .values_list("pk", flat=True).distinct()[:limit])
    cancelled = paid = skipped = 0
    for pk in ids:
        outcome = _expire_one(pk, now)
        cancelled += outcome == "cancelled"
        paid += outcome == "paid"
        skipped += outcome == "skipped"
    return {"checked": len(ids), "cancelled": cancelled, "found_paid": paid, "skipped": skipped}


def _expire_one(order_id, now=None):
    order = Order.objects.filter(pk=order_id).first()
    if order is None or order.payment_status == "paid":
        return "gone"
    if (now or timezone.now()) - order.created_at < expiry_for(order):
        return "gone"                      # e.g. a UPI QR order, which is allowed more time than a card/UPI checkout
    payment_id = None
    if order.razorpay_order_id:
        try:
            if gateway_client() is None:
                return "skipped"          # no keys here, so we cannot tell if it was paid: never cancel blind
            payment_id = captured_payment_for(order)
        except Exception:  # noqa: BLE001
            logger.exception("Could not check Razorpay for order %s; leaving it for the next run", order_id)
            return "skipped"
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        if order.payment_status == "paid":
            return "gone"
        if payment_id:
            settle_payment(order, payment_id, amount_paise=int(order.total * 100), source="expiry-check")
            return "paid"
        items = list(lock_rows(order.items.select_related("product", "seller")))
        active = [i for i in items if i.status != "cancelled"]
        if not active:
            return "gone"
        if any(i.status != "pending" for i in active):
            return "gone"                  # a seller already acted on it: leave it to the normal flow
        cancel_items(order, items, active, by="system", reason="Payment not completed in time")
        customer_email = order.email or getattr(order.user, "email", "")
        notify(order.user, "order", "Order cancelled", f"Order {order.code} was cancelled because the payment wasn't completed. Nothing was charged.", "/orders")
        schedule_order_notification(order, customer_email, "order_cancelled")
    return "cancelled"


def send_refunds():
    """Send queued refunds, and nudge customers whose cash-on-delivery refund is waiting for their UPI/bank details."""
    result = process_due_refunds()
    result["reminded"] = remind_cod_refunds()
    return result


def failed_deliveries():
    from delivery import reverse, services
    return {**services.escalate_failed_deliveries(), **{"pickups_closed": reverse.close_stale_failed_pickups()["closed"]}}


def finalize_courier_claims():
    from delivery import services
    return {"completed": services.finalize_due_courier_claims()}


def prune_old_data():
    from delivery.models import LocationPing
    deleted, _ = LocationPing.objects.filter(created_at__lt=timezone.now() - timedelta(days=7)).delete()
    call_command("flushexpiredtokens", verbosity=0)
    return {"pings_deleted": deleted}


JOBS = (
    ("expire_abandoned_orders", expire_abandoned_orders),
    ("send_refunds", send_refunds),
    ("failed_deliveries", failed_deliveries),
    ("courier_claims", finalize_courier_claims),
    ("cleanup", prune_old_data),
)


def run_all():
    """Run every job once. A failing job never stops the others. Returns {job: summary}."""
    results = {}
    for name, fn in JOBS:
        run = JobRun.objects.create(name=name)
        try:
            summary = fn()
            run.summary = str(summary)[:300]
        except Exception as exc:  # noqa: BLE001
            logger.exception("Job %s failed", name)
            run.ok, run.summary, summary = False, f"{type(exc).__name__}: {exc}"[:300], {"error": str(exc)}
        run.finished_at = timezone.now()
        run.save(update_fields=["ok", "summary", "finished_at"])
        results[name] = summary
    JobRun.objects.filter(started_at__lt=timezone.now() - timedelta(days=14)).delete()
    return results


class RunJobsView(APIView):
    """POST with header `X-Jobs-Token: <JOBS_TOKEN>`. For hosts without a cron service (use any free pinger every 5 min)."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        token = os.environ.get("JOBS_TOKEN", "")
        sent = request.headers.get("X-Jobs-Token", "")
        if not token:
            return Response({"message": "Jobs are not enabled. Set JOBS_TOKEN on the server."}, status=503)
        if not hmac.compare_digest(token.encode(), sent.encode()):
            return Response({"message": "Not allowed."}, status=403)
        return Response(run_all())
