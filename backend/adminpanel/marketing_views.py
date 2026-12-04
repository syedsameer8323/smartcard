"""Admin: platform coupons, homepage banners and store settings (plus the public read endpoints)."""
import re
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Coupon
from shop.serializers import BusinessError
from users.audit import log_action

from .models import Banner, PlatformSetting
from .permissions import IsSuperAdmin
from .views import AdminPagination


class AdminCouponSerializer(serializers.ModelSerializer):
    seller_name = serializers.CharField(source="seller.name", read_only=True, default=None)

    class Meta:
        model = Coupon
        fields = ("id", "code", "discount_type", "discount_value", "minimum_order_value", "expires_at", "usage_limit",
                  "usage_count", "reserved_count", "is_active", "seller_id", "seller_name", "created_at")
        read_only_fields = ("id", "usage_count", "reserved_count", "seller_id", "seller_name", "created_at")
        extra_kwargs = {"code": {"validators": []}}

    def validate_code(self, value):
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,40}", value):
            raise serializers.ValidationError("Use 3 to 40 letters, numbers, dashes or underscores.")
        clash = Coupon.objects.filter(code__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError("This code is already in use.")
        return value

    def validate(self, data):
        kind = data.get("discount_type", getattr(self.instance, "discount_type", None))
        value = data.get("discount_value", getattr(self.instance, "discount_value", None))
        if value is not None and value <= 0:
            raise serializers.ValidationError({"discount_value": "The discount must be more than zero."})
        if kind == Coupon.DiscountType.PERCENTAGE and value is not None and value > 100:
            raise serializers.ValidationError({"discount_value": "A percentage discount cannot be more than 100."})
        if data.get("minimum_order_value") is not None and data["minimum_order_value"] < 0:
            raise serializers.ValidationError({"minimum_order_value": "Cannot be negative."})
        return data


class AdminCouponListCreateView(generics.ListCreateAPIView):
    """Platform-wide coupons have no seller. Sellers' own coupons are listed too so admins can switch them off."""

    permission_classes = [IsSuperAdmin]
    serializer_class = AdminCouponSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = Coupon.objects.select_related("seller")
        p = self.request.query_params
        if p.get("scope") == "platform":
            qs = qs.filter(seller__isnull=True)
        elif p.get("scope") == "seller":
            qs = qs.filter(seller__isnull=False)
        q = (p.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(seller__name__icontains=q))
        return qs.order_by("-created_at")

    def perform_create(self, serializer):
        coupon = serializer.save(seller=None)
        log_action(self.request, "coupon.created", coupon, code=coupon.code)


class AdminCouponDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        coupon = get_object_or_404(Coupon.objects.select_for_update(), pk=pk)
        if coupon.seller_id:
            # Admins may only switch a seller's coupon on or off; the seller owns the rest.
            if set(request.data) - {"is_active"}:
                raise BusinessError("Only the seller can edit their own coupon. You can activate or deactivate it.")
        s = AdminCouponSerializer(coupon, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        coupon = s.save()
        log_action(request, "coupon.updated", coupon, code=coupon.code, changes=sorted(request.data))
        return Response(AdminCouponSerializer(Coupon.objects.select_related("seller").get(pk=pk)).data)

    @transaction.atomic
    def delete(self, request, pk):
        coupon = get_object_or_404(Coupon.objects.select_for_update(), pk=pk)
        if coupon.usage_count or coupon.reserved_count:
            raise BusinessError("This coupon has been used. Deactivate it instead of deleting it.")
        log_action(request, "coupon.deleted", coupon, code=coupon.code)
        coupon.delete()
        return Response(status=204)


class BannerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Banner
        fields = ("id", "title", "subtitle", "image_url", "link_url", "is_active", "sort_order", "starts_at", "ends_at", "created_at")
        read_only_fields = ("id", "created_at")

    def validate_image_url(self, value):
        if not value.startswith("https://"):
            raise serializers.ValidationError("The image link must start with https://")
        return value

    def validate_link_url(self, value):
        value = value.strip()
        # Only same-site paths or https links: blocks javascript: and other script URLs.
        if value and not (value.startswith("/") and not value.startswith("//")) and not value.startswith("https://"):
            raise serializers.ValidationError("Use a path like /products or a full https:// link.")
        return value

    def validate(self, data):
        start, end = data.get("starts_at"), data.get("ends_at")
        if start and end and end <= start:
            raise serializers.ValidationError({"ends_at": "The end time must be after the start time."})
        return data


class AdminBannerListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsSuperAdmin]
    serializer_class = BannerSerializer
    queryset = Banner.objects.all()
    pagination_class = None

    def perform_create(self, serializer):
        banner = serializer.save()
        log_action(self.request, "banner.created", banner, title=banner.title)


class AdminBannerDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        banner = get_object_or_404(Banner, pk=pk)
        s = BannerSerializer(banner, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        banner = s.save()
        log_action(request, "banner.updated", banner, title=banner.title, changes=sorted(request.data))
        return Response(BannerSerializer(banner).data)

    @transaction.atomic
    def delete(self, request, pk):
        banner = get_object_or_404(Banner, pk=pk)
        log_action(request, "banner.deleted", banner, title=banner.title)
        banner.delete()
        return Response(status=204)


class PublicBannerListView(APIView):
    """Banners the storefront shows right now."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        now = timezone.now()
        rows = Banner.objects.filter(is_active=True).filter(
            Q(starts_at__isnull=True) | Q(starts_at__lte=now), Q(ends_at__isnull=True) | Q(ends_at__gt=now))[:10]
        return Response([{"id": b.id, "title": b.title, "subtitle": b.subtitle, "image_url": b.image_url, "link_url": b.link_url} for b in rows])


class SettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlatformSetting
        fields = ("shipping_fee", "free_shipping_above", "gst_percent", "return_window_days", "delivery_partner_fee")
        extra_kwargs = {"delivery_partner_fee": {"required": False}}

    def validate_shipping_fee(self, v):
        if not (Decimal("0") <= v <= Decimal("1000")):
            raise serializers.ValidationError("Shipping fee must be between 0 and 1000.")
        return v

    def validate_free_shipping_above(self, v):
        if v < 0:
            raise serializers.ValidationError("Cannot be negative.")
        return v

    def validate_delivery_partner_fee(self, v):
        if not (Decimal("0") <= v <= Decimal("2000")):
            raise serializers.ValidationError("Partner fee must be between 0 and 2000.")
        return v

    def validate_return_window_days(self, v):
        if v > 60:
            raise serializers.ValidationError("The return window cannot be longer than 60 days (0 turns returns off).")
        return v

    def validate_gst_percent(self, v):
        if not (Decimal("0") <= v <= Decimal("40")):
            raise serializers.ValidationError("GST must be between 0 and 40 percent.")
        return v


class AdminSettingsView(APIView):
    permission_classes = [IsSuperAdmin]

    def get(self, request):
        return Response(SettingSerializer(PlatformSetting.load()).data)

    @transaction.atomic
    def put(self, request):
        setting = PlatformSetting.load()
        before = SettingSerializer(setting).data
        s = SettingSerializer(setting, data=request.data)
        s.is_valid(raise_exception=True)
        setting = s.save(updated_by=request.user)
        log_action(request, "settings.updated", setting, before=dict(before), after=dict(SettingSerializer(setting).data))
        return Response(SettingSerializer(setting).data)


class PublicStoreSettingsView(APIView):
    """What the cart and checkout need to show shipping and GST."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response(SettingSerializer(PlatformSetting.load()).data)
