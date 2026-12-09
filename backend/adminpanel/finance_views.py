"""Admin: seller earnings ledger, payouts and CSV reports."""
import csv
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from shop.models import Order, OrderItem, ReturnRequest
from shop.notifications import notify_safely
from shop.serializers import BusinessError
from users.audit import log_action
from users.deletion import real_users
from users.models import Role, SellerProfile, User

from .models import SellerPayout
from .order_views import day_range
from .permissions import IsSuperAdmin
from config.exports import export_response
from .views import LINE, AdminPagination, money

CENT = Decimal("0.01")
MONEY = DecimalField(max_digits=14, decimal_places=2)
ZERO = Decimal("0.00")
COMMISSION_MONEY = DecimalField(max_digits=18, decimal_places=4)
PERCENT = DecimalField(max_digits=5, decimal_places=2)
# The rate saved on the order item the day it was placed; the seller's current rate only for items that have none.
ITEM_RATE = Coalesce(F("commission_rate"), F("seller__seller_profile__commission_rate"), Value(ZERO), output_field=PERCENT)
ITEM_COMMISSION = ExpressionWrapper(F("price") * F("quantity") * ITEM_RATE / Value(Decimal("100")), output_field=COMMISSION_MONEY)
RETURN_COMMISSION = ExpressionWrapper(
    F("refund_amount") * Coalesce(F("order_item__commission_rate"), F("order_item__seller__seller_profile__commission_rate"), Value(ZERO), output_field=PERCENT)
    / Value(Decimal("100")), output_field=COMMISSION_MONEY)


def ledger_queryset():
    """Per seller: money earned on delivered items, money still in progress, and payouts already made.

    Subqueries (not joins) so the three totals cannot multiply each other.
    """
    def items_total(**flt):
        return Coalesce(
            Subquery(
                OrderItem.objects.filter(seller=OuterRef("user_id"), **flt).order_by().values("seller")
                .annotate(t=Sum(LINE)).values("t"), output_field=MONEY),
            Value(ZERO), output_field=MONEY)

    paid = Coalesce(
        Subquery(SellerPayout.objects.filter(seller=OuterRef("user_id")).order_by().values("seller")
                 .annotate(t=Sum("amount")).values("t"), output_field=MONEY),
        Value(ZERO), output_field=MONEY)
    in_progress = Coalesce(
        Subquery(OrderItem.objects.filter(seller=OuterRef("user_id")).exclude(status__in=("delivered", "cancelled"))
                 .order_by().values("seller").annotate(t=Sum(LINE)).values("t"), output_field=MONEY),
        Value(ZERO), output_field=MONEY)
    # Refunds the seller has already given back on delivered items (completed returns) are not earnings.
    returned = Coalesce(
        Subquery(ReturnRequest.objects.filter(order_item__seller=OuterRef("user_id"), kind="refund", status="completed")
                 .order_by().values("order_item__seller").annotate(t=Sum("refund_amount")).values("t"), output_field=MONEY),
        Value(ZERO), output_field=MONEY)
    # Commission is added up item by item at each item's own saved rate, so changing a seller's rate later only affects new orders.
    commission_earned = Coalesce(
        Subquery(OrderItem.objects.filter(seller=OuterRef("user_id"), status="delivered").order_by().values("seller")
                 .annotate(t=Sum(ITEM_COMMISSION)).values("t"), output_field=COMMISSION_MONEY),
        Value(ZERO), output_field=COMMISSION_MONEY)
    commission_returned = Coalesce(
        Subquery(ReturnRequest.objects.filter(order_item__seller=OuterRef("user_id"), kind="refund", status="completed")
                 .order_by().values("order_item__seller").annotate(t=Sum(RETURN_COMMISSION)).values("t"), output_field=COMMISSION_MONEY),
        Value(ZERO), output_field=COMMISSION_MONEY)
    # What SmartCart charged this seller for delivering their parcels (the platform's delivery fee setting, 0 by default).
    from delivery.models import Shipment
    delivery_fees = Coalesce(
        Subquery(Shipment.objects.filter(seller=OuterRef("user_id"), status="delivered").order_by().values("seller")
                 .annotate(t=Sum("seller_fee")).values("t"), output_field=MONEY),
        Value(ZERO), output_field=MONEY)
    return SellerProfile.objects.select_related("user").annotate(
        delivered_gross=items_total(status="delivered"), in_progress_gross=in_progress, paid_out=paid, returned_total=returned,
        delivery_fee_total=delivery_fees, commission_earned=commission_earned, commission_returned=commission_returned)


def ledger_row(profile):
    gross = profile.delivered_gross
    returns = min(profile.returned_total, gross)
    commission = max(ZERO, profile.commission_earned - min(profile.commission_returned, profile.commission_earned)).quantize(CENT, rounding=ROUND_HALF_UP)
    delivery_fees = min(profile.delivery_fee_total, gross - returns - commission)
    net = gross - returns - commission - delivery_fees
    return {
        "id": profile.id, "seller_id": profile.user_id, "store_name": profile.store_name or profile.user.name,
        "name": profile.user.name, "email": profile.user.email, "commission_rate": str(profile.commission_rate),
        "gross": money(gross), "returns": money(returns), "commission": money(commission), "delivery_fees": money(delivery_fees), "net": money(net),
        "paid_out": money(profile.paid_out), "balance": money(net - profile.paid_out),
        "in_progress": money(profile.in_progress_gross),
    }


class AdminLedgerView(generics.ListAPIView):
    permission_classes = [IsSuperAdmin]
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = ledger_queryset()
        q = (self.request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(store_name__icontains=q) | Q(user__name__icontains=q) | Q(user__email__icontains=q))
        return qs.order_by("-created_at")

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        response = self.get_paginated_response([ledger_row(p) for p in page])
        totals = [ledger_row(p) for p in ledger_queryset()]
        pick = lambda key: money(sum((Decimal(r[key]) for r in totals), ZERO))  # noqa: E731
        response.data["summary"] = {"gross": pick("gross"), "returns": pick("returns"), "commission": pick("commission"), "net": pick("net"),
                                    "paid_out": pick("paid_out"), "balance": pick("balance")}
        return response


class PayoutSerializer(serializers.ModelSerializer):
    seller_name = serializers.CharField(source="seller.name", read_only=True)
    seller_email = serializers.CharField(source="seller.email", read_only=True)
    created_by_name = serializers.CharField(source="created_by.name", read_only=True, default=None)

    class Meta:
        model = SellerPayout
        fields = ("id", "seller_id", "seller_name", "seller_email", "amount", "reference", "note", "created_by_name", "created_at")
        read_only_fields = fields


class AdminPayoutView(generics.ListAPIView):
    """GET lists payouts. POST records one (amount can never exceed what the seller is owed)."""

    permission_classes = [IsSuperAdmin]
    serializer_class = PayoutSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = SellerPayout.objects.select_related("seller", "created_by")
        seller = self.request.query_params.get("seller", "")
        return qs.filter(seller_id=int(seller)) if seller.isdigit() else qs

    @transaction.atomic
    def post(self, request):
        profile = get_object_or_404(SellerProfile.objects.select_for_update(), pk=request.data.get("profile_id"))
        try:
            amount = Decimal(str(request.data.get("amount"))).quantize(CENT, rounding=ROUND_HALF_UP)
        except Exception:
            raise BusinessError("Enter the payout amount as a number.")
        if amount <= 0:
            raise BusinessError("The payout amount must be more than zero.")
        row = ledger_row(ledger_queryset().get(pk=profile.pk))
        if amount > Decimal(row["balance"]):
            raise BusinessError(f"This seller is only owed ₹{row['balance']}.")
        payout = SellerPayout.objects.create(
            seller=profile.user, amount=amount, created_by=request.user,
            reference=str(request.data.get("reference", "")).strip()[:120], note=str(request.data.get("note", "")).strip()[:300])
        log_action(request, "payout.recorded", payout, seller=profile.user.email, amount=str(amount), reference=payout.reference)
        notify_safely(profile.user, "info", "Payout recorded", f"₹{amount} was paid out to you.", "/seller/earnings")
        return Response({"payout": PayoutSerializer(payout).data, "ledger": ledger_row(ledger_queryset().get(pk=profile.pk))}, status=201)


# ---------------- CSV reports ----------------

def safe_cell(value):
    """Stop spreadsheet formula injection: a cell starting with = + - @ would run as a formula in Excel."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def csv_response(name, header, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    response.write("\ufeff")  # lets Excel read ₹ and other characters correctly
    writer = csv.writer(response)
    writer.writerow(header)
    for row in rows:
        writer.writerow([safe_cell(c) for c in row])
    return response


MAX_ROWS = 50000


def report_sales(params):
    qs = OrderItem.objects.select_related("order", "order__user", "seller").order_by("-order__created_at")
    start, end = day_range(params)
    if start:
        qs = qs.filter(order__created_at__gte=start)
    if end:
        qs = qs.filter(order__created_at__lt=end)
    header = ["Order", "Date", "Customer", "Product", "Seller", "Qty", "Unit price", "Line total", "Item status", "Payment method", "Payment status", "Refunded"]
    rows = ((i.order.code, timezone_str(i.order.created_at), i.order.user.email, i.name, i.seller.email if i.seller else "",
             i.quantity, i.price, i.line_total, i.status, i.order.payment_method, i.order.payment_status, i.refund_amount)
            for i in qs[:MAX_ROWS])
    return header, rows


def report_orders(params):
    from .order_views import apply_order_filters
    qs = apply_order_filters(Order.objects.select_related("user"), params).order_by("-created_at")
    header = ["Order", "Date", "Customer", "Email", "Subtotal", "Discount", "Shipping", "Total", "Payment method", "Payment status", "Coupon", "City", "PIN"]
    rows = ((o.code, timezone_str(o.created_at), o.user.name, o.user.email, o.subtotal, o.discount_amount, o.shipping_fee, o.total,
             o.payment_method, o.payment_status, o.coupon_code, o.city, o.postal_code) for o in qs[:MAX_ROWS])
    return header, rows


def report_sellers(params):
    header = ["Store", "Seller", "Email", "Status", "Commission %", "Delivered sales", "Returns refunded", "Commission", "Net earned", "Paid out", "Balance", "In progress"]
    rows = []
    for p in ledger_queryset().order_by("-created_at")[:MAX_ROWS]:
        r = ledger_row(p)
        rows.append([r["store_name"], r["name"], r["email"], p.status, r["commission_rate"], r["gross"], r["returns"], r["commission"], r["net"], r["paid_out"], r["balance"], r["in_progress"]])
    return header, rows


def report_users(params):
    qs = real_users(User.objects.annotate(orders_count=Count("orders", distinct=True))).order_by("-created_at")
    header = ["Name", "Email", "Role", "Active", "Joined", "Orders"]
    return header, ((u.name, u.email, u.role, "yes" if u.is_active else "no", timezone_str(u.created_at), u.orders_count) for u in qs[:MAX_ROWS])


def report_payouts(params):
    header = ["Date", "Seller", "Email", "Amount", "Reference", "Note"]
    qs = SellerPayout.objects.select_related("seller")[:MAX_ROWS]
    return header, ((timezone_str(p.created_at), p.seller.name, p.seller.email, p.amount, p.reference, p.note) for p in qs)


def timezone_str(value):
    from django.utils import timezone
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M")


REPORT_TITLES = {"sales": "Sales report (item level)", "orders": "Orders report", "sellers": "Seller earnings report",
                 "users": "Users report", "payouts": "Payouts report"}
REPORTS = {"sales": report_sales, "orders": report_orders, "sellers": report_sellers, "users": report_users, "payouts": report_payouts}


class AdminReportView(APIView):
    permission_classes = [IsSuperAdmin]

    def get(self, request, name):
        builder = REPORTS.get(name)
        if not builder:
            raise BusinessError("Unknown report.")
        header, rows = builder(request.query_params)
        file_format = str(request.query_params.get("file_format", "csv")).lower()
        log_action(request, "report.exported", None, report=name, format=file_format)
        return export_response(request, f"smartcart-{name}", header, rows, title=REPORT_TITLES.get(name))
