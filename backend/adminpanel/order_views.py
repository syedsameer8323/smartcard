"""Admin: all orders, status override, force-cancel, and payment overview."""
import re
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.cancellation import ABANDONED_PAYMENT_AFTER, cancel_items
from shop.email_notifications import schedule_order_notification
from shop.models import Order, OrderItem, SellerNotification
from shop.serializers import BusinessError
from users.audit import log_action

from .permissions import IsAnyAdmin, IsSuperAdmin
from .views import AdminPagination, money

TIMESTAMP_FIELD = {
    "confirmed": "confirmed_at", "processing": "processing_at", "shipped": "shipped_at",
    "out_for_delivery": "out_for_delivery_at", "delivered": "delivered_at",
}
CUSTOMER_EVENT = {
    "confirmed": "order_confirmed", "shipped": "order_shipped",
    "out_for_delivery": "out_for_delivery", "delivered": "order_delivered",
}
OVERRIDE_STATUSES = ("pending", "confirmed", "processing", "shipped", "out_for_delivery", "delivered")


def day_range(params):
    """(start, end) datetimes from ?date_from=&date_to= (inclusive days). Avoids __date lookups, which
    need time-zone tables on MySQL."""
    start = end = None
    d1, d2 = parse_date(params.get("date_from") or ""), parse_date(params.get("date_to") or "")
    if d1:
        start = timezone.make_aware(datetime.combine(d1, time.min))
    if d2:
        end = timezone.make_aware(datetime.combine(d2 + timedelta(days=1), time.min))
    return start, end


def apply_order_filters(qs, params):
    q = (params.get("q") or "").strip()
    if q:
        m = re.fullmatch(r"(?:ORD-)?0*(\d+)", q, re.IGNORECASE)
        cond = Q(user__email__icontains=q) | Q(user__name__icontains=q) | Q(shipping_name__icontains=q)
        if m:
            cond |= Q(pk=int(m.group(1)))
        qs = qs.filter(cond)
    if params.get("payment_status"):
        qs = qs.filter(payment_status=params["payment_status"])
    if params.get("method"):
        qs = qs.filter(payment_method=params["method"])
    start, end = day_range(params)
    if start:
        qs = qs.filter(created_at__gte=start)
    if end:
        qs = qs.filter(created_at__lt=end)
    return qs


class AdminOrderRowSerializer(serializers.ModelSerializer):
    code = serializers.CharField(read_only=True)
    customer_name = serializers.CharField(source="user.name", read_only=True)
    customer_email = serializers.CharField(source="user.email", read_only=True)
    item_count = serializers.IntegerField(read_only=True)
    statuses = serializers.SerializerMethodField()
    abandoned = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ("id", "code", "customer_name", "customer_email", "total", "payment_method", "payment_status",
                  "payment_reference", "razorpay_order_id", "item_count", "statuses", "abandoned", "created_at")
        read_only_fields = fields

    def get_statuses(self, obj):
        return sorted({i.status for i in obj.items.all()})

    def get_abandoned(self, obj):
        return (obj.payment_method in ("razorpay", "upi_qr") and obj.payment_status in ("pending", "failed")
                and obj.created_at < timezone.now() - ABANDONED_PAYMENT_AFTER)


class AdminOrderListView(generics.ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = AdminOrderRowSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = apply_order_filters(Order.objects.select_related("user"), self.request.query_params)
        status = self.request.query_params.get("status")
        if status:
            # Subquery, not a join, so item_count below still counts every item of the order.
            qs = qs.filter(pk__in=OrderItem.objects.filter(status=status).values("order_id"))
        return qs.annotate(item_count=Count("items", distinct=True)).prefetch_related("items").order_by("-created_at")


def order_detail_payload(order):
    items = list(order.items.select_related("seller"))
    return {
        **AdminOrderRowSerializer(order).data,
        "subtotal": money(order.subtotal), "discount_amount": money(order.discount_amount),
        "shipping_fee": money(order.shipping_fee), "coupon_code": order.coupon_code,
        "shipping": {
            "name": order.shipping_name, "phone": order.phone, "email": order.email,
            "address": ", ".join(x for x in [order.house_building, order.street, order.locality, order.city, order.state, order.postal_code] if x) or order.address,
            "instructions": order.delivery_instructions,
        },
        "items": [{
            "id": i.id, "name": i.name, "quantity": i.quantity, "price": money(i.price), "line_total": money(i.line_total),
            "status": i.status, "seller_name": i.seller.name if i.seller else None, "seller_email": i.seller.email if i.seller else None,
            "refund_amount": money(i.refund_amount), "cancelled_by": i.cancelled_by, "cancel_reason": i.cancel_reason,
            "cancel_note": i.cancel_note, "status_updated_at": i.status_updated_at,
        } for i in items],
    }


class AdminOrderDetailView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request, pk):
        order = get_object_or_404(Order.objects.select_related("user").prefetch_related("items"), pk=pk)
        return Response(order_detail_payload(order))


class AdminOrderItemStatusView(APIView):
    """Override the status of one item (for example when a seller is unresponsive)."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk, item_id):
        order = get_object_or_404(Order.objects.select_for_update(), pk=pk)
        item = get_object_or_404(OrderItem.objects.select_for_update(), pk=item_id, order=order)
        new_status = request.data.get("status")
        if new_status not in OVERRIDE_STATUSES:
            raise BusinessError("Choose a status from pending to delivered. Use Cancel order to cancel.")
        if item.status == "cancelled":
            raise BusinessError("This item is already cancelled.")
        old = item.status
        if old != new_status:
            item.status = new_status
            fields = ["status", "status_updated_at"]
            stamp = TIMESTAMP_FIELD.get(new_status)
            if stamp and not getattr(item, stamp):
                setattr(item, stamp, timezone.now())
                fields.append(stamp)
            item.save(update_fields=fields)

            if new_status == "shipped" and item.seller_id:
                from delivery.services import ensure_shipment

                ensure_shipment(order, item.seller, [item])

            if order.payment_method == "cod":
                open_items = order.items.exclude(status__in=("delivered", "cancelled")).exists()
                if order.payment_status == "cod_pending" and new_status == "delivered" and not open_items:
                    order.payment_status = "cod_collected"
                    order.save(update_fields=["payment_status"])
                elif order.payment_status == "cod_collected" and open_items:
                    order.payment_status = "cod_pending"
                    order.save(update_fields=["payment_status"])

            log_action(request, "order.item_status", order, order=order.code, item=item.name, before=old, after=new_status)
            event = CUSTOMER_EVENT.get(new_status)
            if event:
                schedule_order_notification(order, order.email or order.user.email, event)
        return Response(order_detail_payload(Order.objects.select_related("user").prefetch_related("items").get(pk=pk)))


class AdminOrderCancelView(APIView):
    """Cancel every item that has not been delivered. Paid online orders are refunded automatically."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        note = str(request.data.get("note", "")).strip()[:300]
        if not note:
            raise BusinessError("Please add a note explaining why the order is being cancelled.")
        order = get_object_or_404(Order.objects.select_for_update(), pk=pk)
        # No select_related here: PostgreSQL cannot lock the nullable side of an outer join.
        items = list(order.items.select_for_update())
        to_cancel = [i for i in items if i.status not in ("cancelled", "delivered")]
        if not to_cancel:
            raise BusinessError("There is nothing left to cancel on this order.")
        refund = cancel_items(order, items, to_cancel, by="admin", reason="Cancelled by support", note=note)
        for seller_id in {i.seller_id for i in to_cancel if i.seller_id}:
            SellerNotification.objects.create(
                seller_id=seller_id, order=order, title="Order cancelled",
                message=f"Order {order.code} was cancelled by SmartCart support. Stock was returned to inventory.")
        log_action(request, "order.cancelled", order, order=order.code, note=note, refunded=money(refund))

        fresh = Order.objects.select_related("user").prefetch_related("items").get(pk=pk)
        schedule_order_notification(fresh, fresh.email or fresh.user.email, "order_cancelled")
        for seller_email in fresh.items.exclude(seller__isnull=True).values_list("seller__email", flat=True).distinct():
            if seller_email:
                schedule_order_notification(fresh, seller_email, "seller_order_cancelled")
        return Response({**order_detail_payload(fresh), "refunded": money(refund)})


class AdminPaymentListView(generics.ListAPIView):
    """Payments overview: filters plus headline totals."""

    permission_classes = [IsSuperAdmin]
    serializer_class = AdminOrderRowSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = apply_order_filters(Order.objects.select_related("user"), self.request.query_params)
        return qs.annotate(item_count=Count("items", distinct=True)).prefetch_related("items").order_by("-created_at")

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        base = apply_order_filters(Order.objects.all(), request.query_params)
        online_stale = base.filter(
            payment_method__in=("razorpay", "upi_qr"), payment_status__in=("pending", "failed"),
            created_at__lt=timezone.now() - ABANDONED_PAYMENT_AFTER)

        def total(status):
            return money(base.filter(payment_status=status).aggregate(t=Sum("total"))["t"])

        response.data["summary"] = {
            "paid": total("paid"), "cod_pending": total("cod_pending"), "cod_collected": total("cod_collected"),
            "refunded": money(OrderItem.objects.filter(order__in=base).aggregate(t=Sum("refund_amount"))["t"]),
            "failed_count": base.filter(payment_status="failed").count(),
            "abandoned_count": online_stale.count(),
        }
        return response
