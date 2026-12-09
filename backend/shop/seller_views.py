from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import (
    DecimalField,
    ExpressionWrapper,
    F,
    Sum,
)
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from users.models import SellerProfile, SellerStatus
from users.permissions import IsSeller

from .cancellation import SELLER_REASONS, cancel_items
from .email_notifications import schedule_order_notification
from .models import Order, OrderItem
from .serializers import BusinessError, SellerOrderItemSerializer
from .status import (  # noqa: F401  (re-exported for older imports)
    EMAIL_EVENTS,
    FLOW,
    TIMESTAMP_FIELDS,
    collect_cod_if_complete,
    get_order_status,
)


LINE = ExpressionWrapper(
    F("price") * F("quantity"),
    output_field=DecimalField(max_digits=14, decimal_places=2),
)


def seller_items(user):
    return OrderItem.objects.filter(
        seller=user
    ).select_related("order__user").prefetch_related("shipments")


MAX_RANGE_DAYS = 366


def parse_window(params, today):
    """Analytics window from ?range=7|30|90|180|365 or ?date_from=&date_to= (max 366 days). None if neither is given."""
    from django.utils.dateparse import parse_date

    start = end = None
    d1, d2 = parse_date(params.get("date_from") or ""), parse_date(params.get("date_to") or "")
    if d1 or d2:
        end = min(d2 or today, today)
        start = d1 or end - timedelta(days=29)
    elif (params.get("range") or "").isdigit():
        days = min(max(int(params["range"]), 1), MAX_RANGE_DAYS)
        end, start = today, today - timedelta(days=days - 1)
    else:
        return None
    if start > end:
        start, end = end, start
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        start = end - timedelta(days=MAX_RANGE_DAYS - 1)
    days = (end - start).days + 1
    return {"start": start, "end": end, "days": days, "prev_end": start - timedelta(days=1), "prev_start": start - timedelta(days=days),
            "granularity": "day" if days <= 31 else "week" if days <= 186 else "month"}


def bucket_chart(per_day, window):
    """Revenue per day for short ranges, per week or per month for long ones, so the chart stays readable."""
    start, end, gran = window["start"], window["end"], window["granularity"]
    if gran == "day":
        return [{"date": str(start + timedelta(days=i)), "revenue": f"{per_day.get(start + timedelta(days=i), 0):.2f}"}
                for i in range(window["days"])]
    buckets = {}
    day = start
    while day <= end:
        key = day - timedelta(days=day.weekday()) if gran == "week" else day.replace(day=1)
        key = max(key, start)
        buckets[key] = buckets.get(key, 0) + (per_day.get(day) or 0)
        day += timedelta(days=1)
    return [{"date": str(k), "revenue": f"{v:.2f}"} for k, v in sorted(buckets.items())]


def day_start(day):
    """Midnight at the start of `day` in the project's time zone (Asia/Kolkata), as an aware datetime."""
    return timezone.make_aware(datetime.combine(day, time.min))


def within_days(qs, first, last):
    """Order items created on any day from `first` to `last` inclusive.

    Plain datetime comparisons on purpose: the __date lookup and TruncDate make the database convert
    time zones, which MySQL cannot do unless its time-zone tables are loaded (every day then comes
    back empty). Days are grouped in Python instead (see revenue_by_day).
    """
    return qs.filter(order__created_at__gte=day_start(first), order__created_at__lt=day_start(last + timedelta(days=1)))


def revenue_by_day(qs):
    """{local date: revenue} for the given order items, grouped in Python so it works on every database."""
    totals = {}
    for created, price, quantity in qs.values_list("order__created_at", "price", "quantity").iterator():
        day = timezone.localtime(created).date()
        totals[day] = totals.get(day, 0) + price * quantity
    return totals


class SellerStatsView(APIView):
    permission_classes = [IsSeller]

    def get(self, request):
        user = request.user

        products = Product.objects.filter(seller=user)
        live = seller_items(user).exclude(status="cancelled")

        today = timezone.localdate()
        window = parse_window(request.query_params, today)
        start = window["start"] if window else today - timedelta(days=6)

        # Aggregates that don't need the order/customer rows use a plain query (no joins, no prefetching).
        plain = OrderItem.objects.filter(seller=user).exclude(status="cancelled")
        chart_end = window["end"] if window else today
        per_day = revenue_by_day(within_days(plain, start, chart_end))

        if window:
            chart = bucket_chart(per_day, window)
            period_items = within_days(plain, window["start"], window["end"])
        else:
            chart = [
                {
                    "date": str(start + timedelta(days=i)),
                    "revenue": (
                        f"{per_day.get(start + timedelta(days=i), 0):.2f}"
                    ),
                }
                for i in range(7)
            ]
            period_items = plain

        top = (
            period_items.values("name")
            .annotate(
                units=Sum("quantity"),
                revenue=Sum(LINE),
            )
            .order_by("-revenue")[:5]
        )

        period = None
        if window:
            revenue = period_items.aggregate(t=Sum(LINE))["t"] or 0
            prev_revenue = within_days(plain, window["prev_start"], window["prev_end"]).aggregate(t=Sum(LINE))["t"] or 0
            orders = period_items.values("order").distinct().count()
            period = {
                "days": window["days"], "from": str(window["start"]), "to": str(window["end"]), "granularity": window["granularity"],
                "revenue": f"{revenue:.2f}", "orders": orders, "units": period_items.aggregate(t=Sum("quantity"))["t"] or 0,
                "avg_order_value": f"{(revenue / orders if orders else 0):.2f}", "prev_revenue": f"{prev_revenue:.2f}",
                "change_pct": round((float(revenue) - float(prev_revenue)) / float(prev_revenue) * 100, 1) if prev_revenue else None,
            }

        return Response({
            "period": period,
            "revenue": (
                f"{live.aggregate(t=Sum(LINE))['t'] or 0:.2f}"
            ),
            "orders": live.values("order").distinct().count(),
            "pending": seller_items(user).filter(
                status="pending"
            ).count(),
            "products": products.count(),
            "active_products": products.filter(
                is_active=True
            ).count(),
            "low_stock": products.filter(
                stock__gt=0,
                stock__lte=5,
            ).count(),
            "out_of_stock": products.filter(stock=0).count(),
            "chart": chart,
            "top_products": [
                {
                    "name": row["name"],
                    "units": row["units"],
                    "revenue": f"{row['revenue']:.2f}",
                }
                for row in top
            ],
            "recent": SellerOrderItemSerializer(
                seller_items(user).order_by(
                    "-order__created_at"
                )[:5],
                many=True,
            ).data,
        })


class SellerOrderListView(APIView):
    permission_classes = [IsSeller]

    def get(self, request):
        qs = seller_items(request.user).order_by(
            "-order__created_at",
            "-id",
        )

        status = request.query_params.get("status")

        if status in FLOW:
            qs = qs.filter(status=status)

        return Response(
            SellerOrderItemSerializer(qs[:200], many=True).data
        )


class SellerOrderUpdateView(APIView):
    permission_classes = [IsSeller]

    @transaction.atomic
    def patch(self, request, pk):
        item = get_object_or_404(
            seller_items(request.user).select_for_update(
                of=("self",)
            ),
            pk=pk,
        )

        order = item.order

        # Capture the overall order status before this update.
        old_order_status = get_order_status(order)

        new_status = request.data.get("status")

        if new_status not in FLOW[item.status]:
            raise BusinessError(
                f"Cannot change an order from "
                f"{item.status} to {new_status}."
            )

        # An online order that has not been paid for must not be packed: it may still be cancelled for non-payment.
        if new_status != "cancelled" and order.payment_method in ("razorpay", "upi_qr") and order.payment_status != "paid":
            raise BusinessError("This order is waiting for the customer's payment. You can start on it once payment is confirmed.")

        # Once a delivery partner owns the last mile, the OTP flow is the only way to "delivered".
        if new_status in ("out_for_delivery", "delivered"):
            from delivery.services import item_is_in_shipment

            if item_is_in_shipment(item):
                raise BusinessError(
                    "A delivery partner handles this step. Assign one under Deliveries; the "
                    "customer's delivery code completes the order."
                )

        refund_total = 0

        if new_status == "cancelled":
            # Cancelling restores stock, frees the coupon and refunds the customer if they already paid online.
            reason_key = str(request.data.get("reason", "other"))
            reason = SELLER_REASONS.get(reason_key, SELLER_REASONS["other"])
            note = str(request.data.get("note") or "").strip()[:300]
            order = Order.objects.select_for_update().get(pk=order.pk)
            all_items = list(order.items.all())
            target = next(i for i in all_items if i.id == item.id)
            refund_total = cancel_items(
                order, all_items, [target], by="seller", reason=reason, note=note,
            )
            item = target
        else:
            if new_status == "delivered" and order.payment_method == "cod":
                # Lock the order so two sellers delivering at once cannot both miss the "all delivered" check.
                order = Order.objects.select_for_update().get(pk=order.pk)

            item.status = new_status

            update_fields = [
                "status",
                "status_updated_at",
            ]

            timestamp_field = TIMESTAMP_FIELDS.get(new_status)

            if timestamp_field:
                setattr(
                    item,
                    timestamp_field,
                    timezone.now(),
                )
                update_fields.append(timestamp_field)

            item.save(update_fields=update_fields)

            if new_status == "shipped":
                from delivery.services import ensure_shipment

                ensure_shipment(order, request.user, [item])

            if new_status == "delivered":
                collect_cod_if_complete(order)

        # Refresh item statuses before calculating the overall status.
        new_order_status = get_order_status(order)

        # Always tell the customer when an item is cancelled; otherwise only when the overall status changes.
        if new_status == "cancelled":
            schedule_order_notification(
                order=order,
                recipient=order.email or getattr(order.user, "email", ""),
                event="order_cancelled",
            )
        elif new_order_status != old_order_status:
            event = EMAIL_EVENTS.get(new_order_status)

            if event:
                customer_email = (
                    order.email
                    or getattr(order.user, "email", "")
                )

                schedule_order_notification(
                    order=order,
                    recipient=customer_email,
                    event=event,
                )

        message = f"Order marked as {new_status}"
        if refund_total:
            message += f". ₹{refund_total:.2f} is being refunded to the customer."

        return Response({
            "message": message,
            "item": SellerOrderItemSerializer(item).data,
        })

class SellerProfileView(APIView):
    """The seller's own store name and approval status (shown as a banner in the seller workspace)."""

    permission_classes = [IsSeller]

    @staticmethod
    def _payload(user, profile=None):
        profile = profile or getattr(user, "seller_profile", None)
        if profile is None:
            # Sellers created before approvals existed keep selling.
            return {"store_name": user.name, "status": SellerStatus.APPROVED, "status_reason": ""}
        return {"store_name": profile.store_name, "status": profile.status, "status_reason": profile.status_reason}

    def get(self, request):
        return Response(self._payload(request.user))

    def patch(self, request):
        store_name = str(request.data.get("store_name", "")).strip()[:120]
        if not store_name:
            raise BusinessError("Store name cannot be empty.")
        profile, _ = SellerProfile.objects.get_or_create(
            user=request.user, defaults={"status": SellerStatus.APPROVED}
        )
        profile.store_name = store_name
        profile.save(update_fields=["store_name", "updated_at"])
        # Build the reply from the row just saved, not a profile cached on request.user.
        return Response(self._payload(request.user, profile))
