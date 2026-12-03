"""Admin-only APIs (role == admin). Every state change is written to the audit log."""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from catalog.models import Product
from shop.models import Order, OrderItem
from shop.notifications import notify_safely
from shop.serializers import BusinessError
from users.audit import log_action
from users.deletion import real_users
from users.models import AuditLog, DeletedAccount, Role, SellerProfile, SellerStatus, User
from .emails import notify_seller_status
from .permissions import IsAnyAdmin, IsSuperAdmin

LOW_STOCK = 5
CHART_DAYS = 14

LINE = ExpressionWrapper(
    F("price") * F("quantity"),
    output_field=DecimalField(max_digits=14, decimal_places=2),
)


def money(value):
    return f"{(value or Decimal('0')):.2f}"


class AdminPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 50


def deleted_accounts_summary():
    """Small panel for the dashboard: how many accounts people deleted, and the latest few (masked emails only)."""
    since = timezone.now() - timedelta(days=30)
    by_role = dict(DeletedAccount.objects.order_by().values_list("role").annotate(n=Count("id")))
    return {
        "total": sum(by_role.values()),
        "last_30_days": DeletedAccount.objects.filter(deleted_at__gte=since).count(),
        "by_role": {r.value: by_role.get(r.value, 0) for r in (Role.CUSTOMER, Role.SELLER, Role.DELIVERY)},
        "recent": [{"id": d.id, "role": d.role, "email": d.email_masked, "deleted_at": d.deleted_at.isoformat(), "reason": d.reason,
                    "orders_kept": d.orders_kept, "products_removed": d.products_removed} for d in DeletedAccount.objects.all()[:6]],
    }


class AdminDashboardView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request):
        today = timezone.localdate()
        start = today - timedelta(days=CHART_DAYS - 1)
        live = OrderItem.objects.exclude(status=OrderItem.Status.CANCELLED)

        roles = dict(real_users().order_by().values_list("role").annotate(n=Count("id")))
        sellers = dict(SellerProfile.objects.order_by().values_list("status").annotate(n=Count("id")))
        item_status = dict(OrderItem.objects.order_by().values_list("status").annotate(n=Count("id")))

        # Group by day in Python so it behaves the same on MySQL (no time-zone tables) and PostgreSQL.
        window_start = timezone.make_aware(datetime.combine(start, time.min))
        window_today = timezone.make_aware(datetime.combine(today, time.min))
        per_day = defaultdict(lambda: {"revenue": Decimal("0"), "orders": set()})
        rows = live.filter(order__created_at__gte=window_start).order_by().values_list(
            "order__created_at", "order_id", "price", "quantity"
        )
        for created, order_id, price, qty in rows:
            bucket = per_day[timezone.localtime(created).date()]
            bucket["revenue"] += price * qty
            bucket["orders"].add(order_id)
        chart = []
        for i in range(CHART_DAYS):
            day = start + timedelta(days=i)
            bucket = per_day.get(day)
            chart.append({
                "date": str(day),
                "revenue": money(bucket["revenue"] if bucket else None),
                "orders": len(bucket["orders"]) if bucket else 0,
            })

        top_sellers = (
            live.exclude(seller__isnull=True)
            .order_by()
            .values("seller_id", "seller__name")
            .annotate(revenue=Sum(LINE), units=Sum("quantity"))
            .order_by("-revenue")[:5]
        )
        recent = Order.objects.select_related("user").annotate(item_count=Count("items")).order_by("-created_at")[:6]

        return Response({
            "users": {
                "total": sum(roles.values()),
                "customers": roles.get(Role.CUSTOMER, 0),
                "sellers": roles.get(Role.SELLER, 0),
                "admins": roles.get(Role.ADMIN, 0),
                "blocked": real_users(User.objects.filter(is_active=False)).count(),
            },
            "sellers": {s.value: sellers.get(s.value, 0) for s in SellerStatus},
            "products": {
                "total": Product.objects.count(),
                "active": Product.objects.filter(is_active=True).count(),
                "low_stock": Product.objects.filter(is_active=True, stock__gt=0, stock__lte=LOW_STOCK).count(),
                "out_of_stock": Product.objects.filter(is_active=True, stock=0).count(),
            },
            "orders": {
                "total": Order.objects.count(),
                "today": Order.objects.filter(created_at__gte=window_today).count(),
                "revenue": money(live.aggregate(t=Sum(LINE))["t"]),
                "refunded": money(OrderItem.objects.aggregate(t=Sum("refund_amount"))["t"]),
                "by_status": item_status,
            },
            "deleted_accounts": deleted_accounts_summary(),
            "low_stock_threshold": LOW_STOCK,
            "chart": chart,
            "top_sellers": [
                {"id": r["seller_id"], "name": r["seller__name"], "revenue": money(r["revenue"]), "units": r["units"]}
                for r in top_sellers
            ],
            "recent_orders": [
                {
                    "id": o.id,
                    "code": o.code,
                    "customer": o.user.name,
                    "total": money(o.total),
                    "payment_status": o.payment_status,
                    "items": o.item_count,
                    "created_at": o.created_at,
                }
                for o in recent
            ],
        })


class AdminUserSerializer(serializers.ModelSerializer):
    seller_status = serializers.SerializerMethodField()
    orders_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = User
        fields = ("id", "name", "email", "role", "is_active", "created_at", "last_login", "seller_status", "orders_count")
        read_only_fields = fields

    def get_seller_status(self, obj):
        if obj.role != Role.SELLER:
            return None
        profile = getattr(obj, "seller_profile", None)
        return profile.status if profile else SellerStatus.APPROVED


class AdminUserListView(generics.ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = AdminUserSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = real_users(User.objects.select_related("seller_profile")).annotate(orders_count=Count("orders", distinct=True))
        p = self.request.query_params
        if p.get("role") in Role.values:
            qs = qs.filter(role=p["role"])
        if p.get("state") == "blocked":
            qs = qs.filter(is_active=False)
        elif p.get("state") == "active":
            qs = qs.filter(is_active=True)
        q = (p.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(email__icontains=q))
        return qs.order_by("-created_at")


class AdminUserStatusView(APIView):
    """Block or unblock an account. Blocking also ends the user's existing sessions."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        target = get_object_or_404(User.objects.select_for_update(), pk=pk)
        if target.pk == request.user.pk:
            raise BusinessError("You cannot block your own account.")
        if target.role == Role.ADMIN or target.is_superuser:
            raise BusinessError("Admin accounts can only be changed from the Django admin site.")
        if not isinstance(request.data.get("is_active"), bool):
            raise BusinessError("is_active must be true or false.")
        active = request.data["is_active"]
        reason = str(request.data.get("reason", "")).strip()[:300]
        if not active and not reason:
            raise BusinessError("Please give a reason for blocking this account.")

        if target.is_active != active:
            target.is_active = active
            target.save(update_fields=["is_active", "updated_at"])
            if not active:
                for token in OutstandingToken.objects.filter(user=target):
                    BlacklistedToken.objects.get_or_create(token=token)
            log_action(request, "user.unblocked" if active else "user.blocked", target, email=target.email, reason=reason)
        target.orders_count = target.orders.count()
        return Response(AdminUserSerializer(target).data)


class AdminSellerSerializer(serializers.ModelSerializer):
    seller_id = serializers.IntegerField(source="user_id", read_only=True)
    name = serializers.CharField(source="user.name", read_only=True)
    email = serializers.CharField(source="user.email", read_only=True)
    account_active = serializers.BooleanField(source="user.is_active", read_only=True)
    reviewed_by_name = serializers.CharField(source="reviewed_by.name", read_only=True, default=None)
    products_count = serializers.IntegerField(read_only=True)
    sales_total = serializers.SerializerMethodField()

    class Meta:
        model = SellerProfile
        fields = (
            "id", "seller_id", "name", "email", "store_name", "status", "status_reason", "commission_rate",
            "account_active", "reviewed_by_name", "reviewed_at", "created_at", "products_count", "sales_total",
        )
        read_only_fields = fields

    def get_sales_total(self, obj):
        return money(getattr(obj, "sales_total", None))


def seller_queryset():
    # Subqueries (not joins) so products and sales cannot multiply each other's rows.
    products = (
        Product.objects.filter(seller=OuterRef("user_id")).order_by().values("seller").annotate(c=Count("id")).values("c")
    )
    sales = (
        OrderItem.objects.filter(seller=OuterRef("user_id"))
        .exclude(status=OrderItem.Status.CANCELLED)
        .order_by()
        .values("seller")
        .annotate(t=Sum(LINE))
        .values("t")
    )
    money_field = DecimalField(max_digits=14, decimal_places=2)
    return SellerProfile.objects.select_related("user", "reviewed_by").annotate(
        products_count=Coalesce(Subquery(products), Value(0)),
        sales_total=Coalesce(Subquery(sales, output_field=money_field), Value(Decimal("0.00")), output_field=money_field),
    )


class AdminSellerListView(generics.ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = AdminSellerSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = seller_queryset()
        p = self.request.query_params
        if p.get("status") in SellerStatus.values:
            qs = qs.filter(status=p["status"])
        q = (p.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(store_name__icontains=q) | Q(user__name__icontains=q) | Q(user__email__icontains=q))
        # Pending applications first, then newest.
        return qs.order_by("-created_at")


SELLER_STATUS_TITLES = {
    "approved": "Your seller account is approved",
    "rejected": "Your seller application was not approved",
    "suspended": "Your seller account is suspended",
    "pending": "Your seller account is under review",
}


class AdminSellerDetailView(APIView):
    """Approve / reject / suspend a seller, or change their commission rate."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        profile = get_object_or_404(SellerProfile.objects.select_for_update(), pk=pk)
        changes = {}

        if "status" in request.data:
            new_status = request.data["status"]
            if new_status not in SellerStatus.values:
                raise BusinessError("Unknown status.")
            reason = str(request.data.get("reason", "")).strip()[:300]
            if new_status in (SellerStatus.REJECTED, SellerStatus.SUSPENDED) and not reason:
                raise BusinessError("Please give a reason; the seller will see it.")
            if new_status != profile.status:
                changes["status"] = {"from": profile.status, "to": new_status}
                profile.status = new_status
                profile.status_reason = "" if new_status == SellerStatus.APPROVED else reason
                profile.reviewed_by = request.user
                profile.reviewed_at = timezone.now()

        if "commission_rate" in request.data:
            try:
                rate = Decimal(str(request.data["commission_rate"])).quantize(Decimal("0.01"))
            except Exception:
                raise BusinessError("Commission must be a number.")
            if not (Decimal("0") <= rate <= Decimal("50")):
                raise BusinessError("Commission must be between 0 and 50 percent.")
            if rate != profile.commission_rate:
                changes["commission_rate"] = {"from": str(profile.commission_rate), "to": str(rate)}
                profile.commission_rate = rate

        if changes:
            profile.save()
            action = "seller.status" if "status" in changes else "seller.commission"
            log_action(request, action, profile, seller=profile.user.email, **changes)
            if "status" in changes:
                transaction.on_commit(lambda: notify_seller_status(profile))
                notify_safely(profile.user, "info", SELLER_STATUS_TITLES.get(profile.status, "Seller account updated"),
                              profile.status_reason or "Open your seller workspace to see what changed.", "/seller")
        return Response(AdminSellerSerializer(seller_queryset().get(pk=profile.pk)).data)


class AuditEntrySerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.name", read_only=True, default=None)
    actor_email = serializers.CharField(source="actor.email", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = ("id", "actor_name", "actor_email", "action", "target_type", "target_id", "detail", "ip_address", "created_at")
        read_only_fields = fields


class AdminAuditLogView(generics.ListAPIView):
    permission_classes = [IsSuperAdmin]
    serializer_class = AuditEntrySerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = AuditLog.objects.select_related("actor")
        p = self.request.query_params
        if p.get("action"):
            qs = qs.filter(action__startswith=p["action"])
        q = (p.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(actor__email__icontains=q) | Q(target_id=q) | Q(action__icontains=q))
        return qs
