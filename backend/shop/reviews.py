"""Rules for product reviews: who may write one, and keeping each product's rating up to date."""
from decimal import Decimal

from django.db.models import Avg, Count

from catalog.models import Product

from .models import OrderItem, Review

REVIEW_BLOCKED = "You can review a product once it has been delivered to you."


def delivered_item_for(user, product):
    """The customer's most recent delivered purchase of `product` (what earns the right to review), or None."""
    return (OrderItem.objects.filter(order__user=user, product=product, status="delivered")
            .order_by("-delivered_at", "-id").first())


def recompute_product_rating(product_id):
    """Refresh Product.rating_avg / rating_count from the reviews customers can currently see."""
    agg = Review.objects.filter(product_id=product_id, is_hidden=False).aggregate(avg=Avg("rating"), n=Count("id"))
    avg = Decimal(str(agg["avg"])).quantize(Decimal("0.01")) if agg["avg"] is not None else Decimal("0.00")
    Product.objects.filter(pk=product_id).update(rating_avg=avg, rating_count=agg["n"] or 0)


def rating_summary(product_id):
    rows = Review.objects.filter(product_id=product_id, is_hidden=False).values("rating").annotate(n=Count("id"))
    distribution = {str(i): 0 for i in range(1, 6)}
    for r in rows:
        distribution[str(r["rating"])] = r["n"]
    count = sum(distribution.values())
    total = sum(int(k) * v for k, v in distribution.items())
    average = round(total / count, 2) if count else 0
    return {"average": average, "count": count, "distribution": distribution}
