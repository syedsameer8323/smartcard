from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    icon = models.CharField(max_length=8, blank=True)  # emoji shown on tiles / placeholders

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class ProductQuerySet(models.QuerySet):
    def storefront(self):
        """Products customers may see and buy: active, and sold by an approved seller.

        Sellers without a profile pre-date the approval feature and are treated as approved.
        """
        qs = self.filter(is_active=True, admin_hidden=False)
        if getattr(settings, "SELLER_APPROVAL_REQUIRED", True):
            qs = qs.filter(
                models.Q(seller__seller_profile__isnull=True) | models.Q(seller__seller_profile__status="approved")
            )
        return qs


class Product(models.Model):
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="products")
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="products")
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    stock = models.PositiveIntegerField(default=0)
    image_url = models.URLField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)
    # Set by an admin to take a listing off the storefront; the seller cannot undo it.
    admin_hidden = models.BooleanField(default=False, db_index=True)
    admin_hidden_reason = models.CharField(max_length=300, blank=True)
    # Denormalised from visible reviews (see shop/reviews.py) so lists can sort and filter by rating cheaply.
    rating_avg = models.DecimalField(max_digits=3, decimal_places=2, default=Decimal("0.00"), db_index=True)
    rating_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["is_active", "-created_at"]), models.Index(fields=["price"])]

    def __str__(self):
        return self.name


class ProductImage(models.Model):
    """Extra gallery photos. Product.image_url stays the cover image, so older products keep working."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    url = models.URLField(max_length=500)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.product_id}: {self.url[:40]}"


class ProductVariant(models.Model):
    """A size / colour / pack option with its own stock. Price is the same for every option.

    Product.stock always equals the sum of its variants' stock (kept in sync by the code that
    changes variant stock), so the stock filters, low-stock alerts and the assistant keep working.
    """

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    label = models.CharField(max_length=60)
    stock = models.PositiveIntegerField(default=0)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [models.UniqueConstraint(fields=["product", "label"], name="uniq_variant_label_per_product")]

    def __str__(self):
        return f"{self.product_id}: {self.label}"


class FestivalOffer(models.Model):
    """A time-limited sale a seller runs on some (or all) of their own products.

    The seller's list price (Product.price) is never changed. The discounted price is
    calculated on the server whenever a price is shown, added to a cart or charged.
    """

    FESTIVALS = [
        ("diwali", "Diwali"), ("dussehra", "Dussehra"), ("navratri", "Navratri"), ("holi", "Holi"),
        ("eid", "Eid"), ("christmas", "Christmas"), ("new_year", "New Year"),
        ("republic_day", "Republic Day"), ("independence_day", "Independence Day"),
        ("raksha_bandhan", "Raksha Bandhan"), ("custom", "Custom sale"),
    ]

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="festival_offers")
    name = models.CharField(max_length=80)
    festival = models.CharField(max_length=20, choices=FESTIVALS, default="custom")
    discount_percent = models.DecimalField(
        max_digits=5, decimal_places=2,
        validators=[MinValueValidator(Decimal("1")), MaxValueValidator(Decimal("90"))],
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    apply_to_all = models.BooleanField(default=True)
    products = models.ManyToManyField(Product, blank=True, related_name="festival_offers")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-starts_at", "-id"]
        indexes = [models.Index(fields=["is_active", "starts_at", "ends_at"], name="offer_active_window_idx")]

    def __str__(self):
        return f"{self.name} ({self.discount_percent}%)"

    @property
    def status(self):
        now = timezone.now()
        if not self.is_active:
            return "paused"
        if self.ends_at <= now:
            return "ended"
        if self.starts_at > now:
            return "scheduled"
        return "live"
