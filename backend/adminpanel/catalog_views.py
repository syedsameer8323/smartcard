"""Admin: product moderation and category management."""
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Category, Product
from shop.notifications import notify_safely
from shop.serializers import BusinessError
from users.audit import log_action

from .permissions import IsAnyAdmin, IsSuperAdmin
from .views import AdminPagination

LOW_STOCK = 5


class AdminProductSerializer(serializers.ModelSerializer):
    seller_name = serializers.CharField(source="seller.name", read_only=True)
    seller_email = serializers.CharField(source="seller.email", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)

    class Meta:
        model = Product
        fields = ("id", "name", "price", "stock", "image_url", "is_active", "admin_hidden", "admin_hidden_reason",
                  "seller_id", "seller_name", "seller_email", "category", "category_name", "created_at")
        read_only_fields = fields


class AdminProductListView(generics.ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = AdminProductSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = Product.objects.select_related("seller", "category")
        p = self.request.query_params
        state = p.get("state")
        if state == "hidden":
            qs = qs.filter(admin_hidden=True)
        elif state == "visible":
            qs = qs.filter(admin_hidden=False, is_active=True)
        elif state == "inactive":
            qs = qs.filter(is_active=False)
        elif state == "low":
            qs = qs.filter(stock__gt=0, stock__lte=LOW_STOCK)
        elif state == "out":
            qs = qs.filter(stock=0)
        if p.get("category", "").isdigit():
            qs = qs.filter(category_id=int(p["category"]))
        if p.get("seller", "").isdigit():
            qs = qs.filter(seller_id=int(p["seller"]))
        q = (p.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(seller__name__icontains=q) | Q(seller__email__icontains=q))
        return qs.order_by("-created_at")


def _reason(request, required):
    reason = str(request.data.get("reason", "")).strip()[:300]
    if required and not reason:
        raise BusinessError("Please give a reason; the seller will see it.")
    return reason


class AdminProductModerateView(APIView):
    """Hide a listing from customers (or restore it). The seller can see the reason."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        product = get_object_or_404(Product.objects.select_for_update(), pk=pk)
        hidden = request.data.get("hidden")
        if not isinstance(hidden, bool):
            raise BusinessError("hidden must be true or false.")
        reason = _reason(request, required=hidden)
        if product.admin_hidden != hidden:
            product.admin_hidden = hidden
            product.admin_hidden_reason = reason if hidden else ""
            product.save(update_fields=["admin_hidden", "admin_hidden_reason", "updated_at"])
            log_action(request, "product.hidden" if hidden else "product.restored", product, name=product.name, reason=reason)
            if product.seller_id:
                notify_safely(product.seller, "info", "A product was hidden by SmartCart" if hidden else "A product is visible again",
                              f"{product.name}: {reason}" if hidden and reason else product.name, "/seller/products")
        return Response(AdminProductSerializer(Product.objects.select_related("seller", "category").get(pk=pk)).data)


class AdminProductBulkView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request):
        ids = request.data.get("ids")
        hidden = request.data.get("hidden")
        if not isinstance(ids, list) or not ids or len(ids) > 100 or not all(isinstance(i, int) for i in ids):
            raise BusinessError("Select between 1 and 100 products.")
        if not isinstance(hidden, bool):
            raise BusinessError("hidden must be true or false.")
        reason = _reason(request, required=hidden)
        count = Product.objects.filter(pk__in=ids).exclude(admin_hidden=hidden).update(
            admin_hidden=hidden, admin_hidden_reason=reason if hidden else ""
        )
        log_action(request, "product.bulk_hidden" if hidden else "product.bulk_restored", None, count=count, ids=ids, reason=reason)
        return Response({"updated": count})


class AdminProductDeleteView(APIView):
    """Remove a listing for good. Past orders keep their own copy of the product details."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def delete(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        log_action(request, "product.deleted", product, name=product.name, seller=product.seller.email)
        product.delete()
        return Response(status=204)


class AdminCategorySerializer(serializers.ModelSerializer):
    products_count = serializers.IntegerField(read_only=True, default=0)
    slug = serializers.SlugField(required=False, allow_blank=True)

    class Meta:
        model = Category
        fields = ("id", "name", "slug", "icon", "products_count")

    def validate_name(self, value):
        value = value.strip()
        clash = Category.objects.filter(name__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError("A category with this name already exists.")
        return value

    def _unique_slug(self, base, exclude_pk=None):
        slug, n = base or "category", 2
        while Category.objects.filter(slug=slug).exclude(pk=exclude_pk).exists():
            slug = f"{base}-{n}"
            n += 1
        return slug

    def create(self, validated):
        validated["slug"] = self._unique_slug(slugify(validated.get("slug") or validated["name"]))
        return super().create(validated)

    def update(self, instance, validated):
        if validated.get("slug"):
            validated["slug"] = self._unique_slug(slugify(validated["slug"]), instance.pk)
        else:
            validated.pop("slug", None)
        return super().update(instance, validated)


class AdminCategoryListCreateView(generics.ListCreateAPIView):
    serializer_class = AdminCategorySerializer
    queryset = Category.objects.annotate(products_count=Count("products")).order_by("name")
    pagination_class = None

    def get_permissions(self):
        return [IsSuperAdmin() if self.request.method == "POST" else IsAnyAdmin()]

    def perform_create(self, serializer):
        category = serializer.save()
        log_action(self.request, "category.created", category, name=category.name)


class AdminCategoryDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        category = get_object_or_404(Category, pk=pk)
        before = category.name
        s = AdminCategorySerializer(category, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        category = s.save()
        log_action(request, "category.updated", category, before=before, after=category.name)
        category.products_count = category.products.count()
        return Response(AdminCategorySerializer(category).data)

    @transaction.atomic
    def delete(self, request, pk):
        category = get_object_or_404(Category, pk=pk)
        n = category.products.count()
        if n:
            raise BusinessError(f"This category still has {n} product{'s' if n != 1 else ''}. Move or remove them first.")
        log_action(request, "category.deleted", category, name=category.name)
        category.delete()
        return Response(status=204)
