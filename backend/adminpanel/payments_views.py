"""Admin: is money flowing correctly? Webhook, background jobs, refunds that need a person."""
import os
from datetime import timedelta

from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import JobRun, Order, Refund, WebhookEvent
from shop.refund_flow import approve_refund, mark_done_manually, retry_now
from shop.serializers import BusinessError
from users.audit import log_action

from .permissions import IsAnyAdmin, IsSuperAdmin

JOB_NAMES = ("expire_abandoned_orders", "send_refunds", "failed_deliveries", "courier_claims", "cleanup")


def refund_row(r, *, full=False):
    """`full` (super admins only) includes the customer's real UPI/bank details; everyone else sees them masked.

    `items` says exactly which products the money is for, so an admin always knows what a refund covers."""
    from shop.refund_flow import mask_payout
    items = [{"id": i.id, "name": i.name, "quantity": i.quantity, "variant": i.variant_label, "amount": float(i.refund_amount or 0)} for i in r.items.all()]
    rr = r.return_request
    reason = ""
    if rr is not None:
        reason = f"{rr.get_kind_display()}: {rr.get_reason_display()}"
    elif r.kind == "cancellation":
        reason = next((i.cancel_reason for i in r.items.all() if i.cancel_reason), "") or "Order cancelled"
    elif r.kind == "late_payment":
        reason = "Payment arrived after the order was cancelled"
    return {"method": r.method, "payout_method": r.payout_method,
            "payout": r.payout_details if full else mask_payout(r.payout_method, r.payout_details), "id": r.id, "order_code": r.order.code, "order_id": r.order_id, "kind": r.kind, "amount": float(r.amount), "status": r.status,
            "items": items, "reason": reason, "customer_name": r.order.user.name if r.order.user_id else "", "payment_method": r.order.payment_method,
            "approved_by": r.approved_by.name if r.approved_by_id else "", "approved_at": r.approved_at,
            "attempts": r.attempts, "last_error": r.last_error, "gateway_refund_id": r.gateway_refund_id, "simulated": r.simulated,
            "created_at": r.created_at, "next_attempt_at": r.next_attempt_at, "processed_at": r.processed_at}


def _refunds():
    return Refund.objects.select_related("order", "order__user", "return_request", "approved_by").prefetch_related("items")


class PaymentsHealthView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request):
        now = timezone.now()
        key = os.environ.get("RAZORPAY_KEY_ID", "")
        mode = "not_configured" if not key else "test" if key.startswith("rzp_test_") else "live"
        last_event = WebhookEvent.objects.order_by("-received_at").first()
        jobs = {}
        for name in JOB_NAMES:
            run = JobRun.objects.filter(name=name).order_by("-started_at").first()
            jobs[name] = {"last_run": run.started_at if run else None, "ok": run.ok if run else None, "summary": run.summary if run else ""}
        newest = max((j["last_run"] for j in jobs.values() if j["last_run"]), default=None)
        counts = {r["status"]: r["n"] for r in Refund.objects.values("status").annotate(n=Count("id"))}
        waiting = Order.objects.filter(payment_method__in=("razorpay", "upi_qr"), payment_status__in=("pending", "failed"), items__status="pending").distinct().count()
        attention = _refunds().filter(status__in=("needs_attention", "failed"))[:50]
        to_approve = _refunds().filter(status="awaiting_admin").order_by("created_at")[:50]
        full = IsSuperAdmin().has_permission(request, self)
        cod_to_pay = _refunds().filter(method="manual", status="to_pay").order_by("created_at")[:50]
        from django.db.models import Sum
        month = now - timedelta(days=30)
        sent = Refund.objects.filter(status="processed", processed_at__gte=month)
        waiting_qs = Refund.objects.filter(status__in=("awaiting_admin", "queued", "sending", "failed"))
        totals = {
            "sent_count": sent.count(), "sent_amount": float(sent.aggregate(t=Sum("amount"))["t"] or 0),
            "simulated_count": sent.filter(simulated=True).count(),
            "waiting_count": waiting_qs.count(), "waiting_amount": float(waiting_qs.aggregate(t=Sum("amount"))["t"] or 0),
        }
        recent = _refunds().order_by("-created_at")[:15]
        problems = []
        if mode == "not_configured":
            problems.append("Razorpay keys are not set.")
        if not os.environ.get("RAZORPAY_WEBHOOK_SECRET"):
            problems.append("RAZORPAY_WEBHOOK_SECRET is not set, so payments made after the customer closes the page are not confirmed.")
        elif last_event is None:
            problems.append("No webhook has been received yet. Check the webhook URL and events in the Razorpay dashboard.")
        if newest is None or now - newest > timedelta(minutes=20):
            problems.append("Background jobs have not run in the last 20 minutes. Abandoned orders and refund retries are not being handled.")
        if counts.get("awaiting_admin"):
            problems.append(f"{counts['awaiting_admin']} online refund(s) are waiting for your approval.")
        if counts.get("to_pay"):
            problems.append(f"{counts['to_pay']} cash-on-delivery refund(s) are waiting for you to pay them.")
        if counts.get("needs_attention"):
            problems.append(f"{counts['needs_attention']} refund(s) need attention.")
        return Response({
            "mode": mode, "webhook_secret_set": bool(os.environ.get("RAZORPAY_WEBHOOK_SECRET")),
            "last_webhook_at": last_event.received_at if last_event else None,
            "webhook_events_24h": WebhookEvent.objects.filter(received_at__gte=now - timedelta(hours=24)).count(),
            "jobs": jobs, "refunds": counts, "unpaid_online_orders": waiting, "problems": problems,
            "attention": [refund_row(r) for r in attention],
            "refund_totals": totals, "recent_refunds": [refund_row(r) for r in recent],
            "cod_to_pay": [refund_row(r, full=full) for r in cod_to_pay],
            "online_to_approve": [refund_row(r) for r in to_approve],
            "approval_required": __import__("adminpanel.models", fromlist=["PlatformSetting"]).PlatformSetting.load().online_refunds_need_approval,
        })


class RefundListView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request):
        qs = _refunds()
        if request.query_params.get("status") in Refund.Status.values:
            qs = qs.filter(status=request.query_params["status"])
        full = IsSuperAdmin().has_permission(request, self)
        return Response({"results": [refund_row(r, full=full) for r in qs[:100]]})


class RefundRetryView(APIView):
    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        refund = get_object_or_404(Refund, pk=pk)
        try:
            result = retry_now(refund.pk)
        except ValueError as exc:
            raise BusinessError(str(exc))
        log_action(request, "refund.retry", refund.order, order=refund.order.code, refund=refund.pk)
        refund.refresh_from_db()
        return Response(refund_row(refund))


class RefundMarkDoneView(APIView):
    """The money was returned another way (bank transfer or the Razorpay dashboard): stop retrying and record how."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        reference = str(request.data.get("reference") or "").strip()
        if len(reference) < 3:
            raise BusinessError("Enter the reference of the refund you made (for example the Razorpay refund id or bank UTR).")
        refund = get_object_or_404(Refund, pk=pk)
        try:
            mark_done_manually(refund.pk, reference)
        except ValueError as exc:
            raise BusinessError(str(exc))
        log_action(request, "refund.manual", refund.order, order=refund.order.code, refund=refund.pk, reference=reference)
        refund.refresh_from_db()
        return Response(refund_row(refund))


class RefundApproveView(APIView):
    """Approve a waiting online refund: it is sent to Razorpay straight away."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        refund = get_object_or_404(Refund, pk=pk)
        try:
            result = approve_refund(refund.pk, request.user)
        except ValueError as exc:
            raise BusinessError(str(exc))
        log_action(request, "refund.approve", refund.order, order=refund.order.code, refund=refund.pk, amount=str(refund.amount))
        return Response(refund_row(_refunds().get(pk=result.pk)))
