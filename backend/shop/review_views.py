"""Customer-facing review endpoints."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from users.permissions import IsCustomer

from .models import Review
from .reviews import REVIEW_BLOCKED, delivered_item_for, rating_summary, recompute_product_rating
from .serializers import BusinessError


def public_name(user):
    """'Priya Sharma' -> 'Priya S.' so reviews never expose a full name."""
    parts = (user.name or "").split()
    if not parts:
        return "Customer"
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."


class ReviewSerializer(serializers.ModelSerializer):
    reviewer = serializers.SerializerMethodField()
    verified = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = ("id", "rating", "title", "body", "reviewer", "verified", "created_at", "updated_at")
        read_only_fields = fields

    def get_reviewer(self, obj):
        return public_name(obj.user)

    def get_verified(self, obj):
        return obj.order_item_id is not None


class ReviewPagination(PageNumberPagination):
    page_size = 6
    page_size_query_param = "page_size"
    max_page_size = 30


class ReviewListView(generics.ListAPIView):
    """Public: the visible reviews of a product plus its rating summary."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ReviewSerializer
    pagination_class = ReviewPagination
    SORTS = {"recent": ("-created_at",), "high": ("-rating", "-created_at"), "low": ("rating", "-created_at")}

    def get_queryset(self):
        product = get_object_or_404(Product.objects.storefront(), pk=self.kwargs["product_id"])
        qs = Review.objects.filter(product=product, is_hidden=False).select_related("user")
        p = self.request.query_params
        if p.get("rating", "").isdigit() and 1 <= int(p["rating"]) <= 5:
            qs = qs.filter(rating=int(p["rating"]))
        return qs.order_by(*self.SORTS.get(p.get("sort"), self.SORTS["recent"]), "-id")

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        response.data["summary"] = rating_summary(self.kwargs["product_id"])
        return response


def _clean_review(data):
    rating = data.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        raise BusinessError("Please choose a rating from 1 to 5 stars.")
    title = str(data.get("title") or "").strip()
    body = str(data.get("body") or "").strip()
    if len(title) > 100:
        raise BusinessError("Keep the review title under 100 characters.")
    if len(body) > 2000:
        raise BusinessError("Keep the review under 2000 characters.")
    return rating, title, body


class MyReviewView(APIView):
    """The signed-in customer's own review of one product: check eligibility, write/edit, delete."""

    permission_classes = [IsCustomer]

    def get(self, request, product_id):
        product = get_object_or_404(Product, pk=product_id)
        review = Review.objects.filter(user=request.user, product=product).first()
        can = review is not None or delivered_item_for(request.user, product) is not None
        return Response({
            "can_review": can,
            "reason": "" if can else REVIEW_BLOCKED,
            "review": ReviewSerializer(review).data if review else None,
            "is_hidden": bool(review and review.is_hidden),
        })

    @transaction.atomic
    def put(self, request, product_id):
        product = get_object_or_404(Product, pk=product_id)
        rating, title, body = _clean_review(request.data)
        review = Review.objects.select_for_update().filter(user=request.user, product=product).first()
        created = review is None
        if created:
            item = delivered_item_for(request.user, product)
            if item is None:
                raise BusinessError(REVIEW_BLOCKED)
            review = Review(user=request.user, product=product, order_item=item)
        review.rating, review.title, review.body = rating, title, body
        review.save()  # an admin-hidden review stays hidden when its author edits it
        recompute_product_rating(product.pk)
        return Response({"message": "Thanks for your review!" if created else "Your review was updated.",
                         "review": ReviewSerializer(review).data}, status=201 if created else 200)

    @transaction.atomic
    def delete(self, request, product_id):
        review = get_object_or_404(Review, user=request.user, product_id=product_id)
        review.delete()
        recompute_product_rating(product_id)
        return Response(status=204)
