"""Admin: review moderation queue and delivery-area (PIN code) management."""
import re

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from delivery.models import ServiceablePincode
from delivery.pincode import PIN_RE
from shop.models import Review
from shop.reviews import recompute_product_rating
from shop.serializers import BusinessError
from users.audit import log_action

from .permissions import IsAnyAdmin, IsSuperAdmin
from .views import AdminPagination


class AdminReviewSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    user_name = serializers.CharField(source="user.name", read_only=True)
    user_email = serializers.CharField(source="user.email", read_only=True)

    class Meta:
        model = Review
        fields = ("id", "product", "product_name", "user_name", "user_email", "rating", "title", "body",
                  "is_hidden", "hidden_reason", "created_at")
        read_only_fields = fields


class AdminReviewListView(generics.ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = AdminReviewSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = Review.objects.select_related("product", "user")
        p = self.request.query_params
        if p.get("state") == "hidden":
            qs = qs.filter(is_hidden=True)
        elif p.get("state") == "visible":
            qs = qs.filter(is_hidden=False)
        if p.get("rating", "").isdigit():
            qs = qs.filter(rating=int(p["rating"]))
        if q := (p.get("q") or "").strip():
            qs = qs.filter(Q(product__name__icontains=q) | Q(user__email__icontains=q) | Q(user__name__icontains=q)
                           | Q(title__icontains=q) | Q(body__icontains=q))
        return qs.order_by("-created_at")


class AdminReviewModerateView(APIView):
    """Hide an inappropriate review (the reason is logged) or bring it back."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        review = get_object_or_404(Review.objects.select_for_update(), pk=pk)
        hidden = request.data.get("hidden")
        if not isinstance(hidden, bool):
            raise BusinessError("hidden must be true or false.")
        reason = str(request.data.get("reason", "")).strip()[:300]
        if hidden and not reason:
            raise BusinessError("Please give a reason for hiding this review.")
        if review.is_hidden != hidden:
            review.is_hidden = hidden
            review.hidden_reason = reason if hidden else ""
            review.save(update_fields=["is_hidden", "hidden_reason", "updated_at"])
            recompute_product_rating(review.product_id)
            log_action(request, "review.hidden" if hidden else "review.restored", review,
                       product=review.product_id, reason=reason)
        return Response(AdminReviewSerializer(Review.objects.select_related("product", "user").get(pk=pk)).data)


class AdminReviewDeleteView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def delete(self, request, pk):
        review = get_object_or_404(Review, pk=pk)
        product_id = review.product_id
        log_action(request, "review.deleted", review, product=product_id, rating=review.rating)
        review.delete()
        recompute_product_rating(product_id)
        return Response(status=204)


# ---------------------------------------------------------------- delivery areas

class ServiceAreaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceablePincode
        fields = ("id", "pincode", "city", "state", "min_days", "max_days", "cod_available", "is_active")
        read_only_fields = ("id",)

    def validate_pincode(self, value):
        value = value.strip()
        if not PIN_RE.match(value):
            raise serializers.ValidationError("A PIN code is 6 digits and does not start with 0.")
        return value

    def validate(self, attrs):
        lo = attrs.get("min_days", getattr(self.instance, "min_days", 2))
        hi = attrs.get("max_days", getattr(self.instance, "max_days", 4))
        if hi < lo:
            raise serializers.ValidationError({"max_days": "Latest delivery days cannot be less than the earliest."})
        if hi > 30:
            raise serializers.ValidationError({"max_days": "Delivery time cannot be more than 30 days."})
        return attrs


class AdminServiceAreaListView(generics.ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = ServiceAreaSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = ServiceablePincode.objects.all()
        p = self.request.query_params
        if p.get("state") == "active":
            qs = qs.filter(is_active=True)
        elif p.get("state") == "inactive":
            qs = qs.filter(is_active=False)
        if q := (p.get("q") or "").strip():
            qs = qs.filter(Q(pincode__startswith=q) | Q(city__icontains=q) | Q(state__icontains=q))
        return qs


class AdminServiceAreaCreateView(APIView):
    """Add one PIN code, or many at once by pasting a list (commas, spaces or new lines)."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request):
        raw = str(request.data.get("pincodes", ""))
        pins = list(dict.fromkeys(x for x in re.split(r"[\s,;]+", raw) if x))
        if not pins:
            raise BusinessError("Enter at least one PIN code.")
        if len(pins) > 2000:
            raise BusinessError("Add at most 2000 PIN codes at a time.")
        bad = [x for x in pins if not PIN_RE.match(x)]
        if bad:
            raise BusinessError(f"These are not valid PIN codes: {', '.join(bad[:5])}{'…' if len(bad) > 5 else ''}")
        defaults = {k: request.data[k] for k in ("city", "state", "min_days", "max_days", "cod_available") if k in request.data}
        check = ServiceAreaSerializer(data={"pincode": pins[0], **defaults})
        check.is_valid(raise_exception=True)
        values = {k: v for k, v in check.validated_data.items() if k != "pincode"}
        existing = set(ServiceablePincode.objects.filter(pincode__in=pins).values_list("pincode", flat=True))
        new = [ServiceablePincode(pincode=x, **values) for x in pins if x not in existing]
        ServiceablePincode.objects.bulk_create(new)
        log_action(request, "servicearea.added", None, added=len(new), skipped=len(existing), sample=pins[:5])
        return Response({"added": len(new), "skipped": len(existing)}, status=201)


class AdminServiceAreaDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        area = get_object_or_404(ServiceablePincode, pk=pk)
        s = ServiceAreaSerializer(area, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        log_action(request, "servicearea.updated", area, **{k: str(v) for k, v in s.validated_data.items()})
        return Response(s.data)

    @transaction.atomic
    def delete(self, request, pk):
        area = get_object_or_404(ServiceablePincode, pk=pk)
        log_action(request, "servicearea.deleted", area, pincode=area.pincode)
        area.delete()
        return Response(status=204)
