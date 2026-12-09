"""Seller-facing earnings: what I've sold, what the marketplace kept, what I've been paid."""
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import OrderItem, ReturnRequest
from users.models import SellerProfile
from users.permissions import IsSeller

from config.exports import export_response

from .finance_views import CENT, ZERO, ledger_queryset, ledger_row, timezone_str
from .models import SellerPayout
from .order_views import day_range
from .views import AdminPagination, money

MAX_EXPORT_ROWS = 20000


def _own_ledger(user):
    """The seller's ledger row (zeros if they have no seller profile yet)."""
    profile = ledger_queryset().filter(user=user).first()
    if profile is None:
        return {"commission_rate": "0.00", "gross": "0.00", "returns": "0.00", "commission": "0.00", "net": "0.00",
                "paid_out": "0.00", "balance": "0.00", "in_progress": "0.00", "delivery_fees": "0.00", "store_name": user.name}
    return ledger_row(profile)


def _rate(user):
    profile = SellerProfile.objects.filter(user=user).only("commission_rate").first()
    return profile.commission_rate if profile else ZERO


def _delivered(user, params):
    """The seller's delivered items, optionally limited to a delivery-date range (?date_from=&date_to=)."""
    qs = OrderItem.objects.filter(seller=user, status="delivered").select_related("order")
    start, end = day_range(params)
    if start:
        qs = qs.filter(delivered_at__gte=start)
    if end:
        qs = qs.filter(delivered_at__lt=end)
    return qs.order_by("-delivered_at", "-id")


def _period_delivery_fees(user, params):
    """What SmartCart charged this seller for delivering parcels in the chosen period (usually 0)."""
    from delivery.models import Shipment

    qs = Shipment.objects.filter(seller=user, status="delivered")
    start, end = day_range(params)
    if start:
        qs = qs.filter(delivered_at__gte=start)
    if end:
        qs = qs.filter(delivered_at__lt=end)
    return qs.aggregate(t=Sum("seller_fee"))["t"] or ZERO


def _returned_by_item(item_ids):
    rows = (ReturnRequest.objects.filter(order_item_id__in=item_ids, kind="refund", status="completed")
            .values("order_item_id").annotate(t=Sum("refund_amount")))
    return {r["order_item_id"]: r["t"] for r in rows}


def _commission(amount, rate):
    return (amount * rate / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)


def _item_row(item, rate, returned):
    line = item.price * item.quantity
    back = min(returned.get(item.id, ZERO), line)
    fee = _commission(line - back, item.commission_rate if item.commission_rate is not None else rate)
    return {"id": item.id, "delivered_at": item.delivered_at.isoformat() if item.delivered_at else None,
            "order_code": item.order.code, "name": item.name, "quantity": item.quantity, "line_total": money(line),
            "returned": money(back), "commission": money(fee), "net": money(line - back - fee)}


class SellerEarningsView(APIView):
    """Totals for the whole account plus the chosen period, and the latest payouts."""

    permission_classes = [IsSeller]

    def get(self, request):
        rate = _rate(request.user)
        items = list(_delivered(request.user, request.query_params))
        returned = _returned_by_item([i.id for i in items])
        rows = [_item_row(i, rate, returned) for i in items]
        total = lambda key: money(sum((Decimal(r[key]) for r in rows), ZERO))  # noqa: E731
        fees = _period_delivery_fees(request.user, request.query_params)
        period = {"orders": len({i.order_id for i in items}), "units": sum(i.quantity for i in items),
                  "sales": total("line_total"), "returned": total("returned"), "commission": total("commission"),
                  "delivery_fees": money(fees), "net": money(Decimal(total("net")) - fees)}
        payouts = SellerPayout.objects.filter(seller=request.user)[:5]
        return Response({"account": _own_ledger(request.user), "period": period,
                         "recent_payouts": [{"id": p.id, "amount": money(p.amount), "reference": p.reference, "note": p.note,
                                             "created_at": p.created_at.isoformat()} for p in payouts]})


class SellerEarningsItemsView(generics.ListAPIView):
    """One row per delivered item: sale, refund, commission and what the seller keeps."""

    permission_classes = [IsSeller]
    pagination_class = AdminPagination

    def get_queryset(self):
        return _delivered(self.request.user, self.request.query_params)

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        rate = _rate(request.user)
        returned = _returned_by_item([i.id for i in page])
        response = self.get_paginated_response([_item_row(i, rate, returned) for i in page])
        response.data["commission_rate"] = str(rate)
        return response


class SellerPayoutSerializer(serializers.ModelSerializer):
    class Meta:
        model = SellerPayout
        fields = ("id", "amount", "reference", "note", "created_at")
        read_only_fields = fields


class SellerPayoutListView(generics.ListAPIView):
    permission_classes = [IsSeller]
    serializer_class = SellerPayoutSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        return SellerPayout.objects.filter(seller=self.request.user)


class SellerEarningsExportView(APIView):
    """CSV of the delivered items in the chosen period, for the seller's own books."""

    permission_classes = [IsSeller]

    def get(self, request):
        rate = _rate(request.user)
        items = list(_delivered(request.user, request.query_params)[:MAX_EXPORT_ROWS])
        returned = _returned_by_item([i.id for i in items])
        rows = []
        for i in items:
            r = _item_row(i, rate, returned)
            rows.append([timezone_str(i.delivered_at) if i.delivered_at else "", r["order_code"], r["name"], r["quantity"], r["line_total"],
                         r["returned"], f"{rate}%", r["commission"], r["net"]])
        return export_response(request, "my-earnings", ["Delivered", "Order", "Item", "Qty", "Sale", "Refunded", "Commission rate", "Commission", "You keep"], rows,
                               title="My earnings")
