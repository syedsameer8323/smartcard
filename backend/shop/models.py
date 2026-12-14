from django.conf import settings
from django.db import models
from django.utils import timezone
import hashlib
from catalog.models import Product, ProductVariant


class CartItem(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cart_items",
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    # Which size / colour was chosen (null for products without options).
    variant = models.ForeignKey(ProductVariant, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    quantity = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "product"],
                condition=models.Q(variant__isnull=True),
                name="uniq_cart_user_product_novariant",
            ),
            models.UniqueConstraint(
                fields=["user", "product", "variant"],
                name="uniq_cart_user_product_variant",
            ),
        ]
        ordering = ["-updated_at"]


class WishlistItem(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wishlist_items",
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "product"],
                name="uniq_wish_user_product",
            )
        ]
        ordering = ["-created_at"]


class Order(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    shipping_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    address = models.CharField(max_length=300)
    city = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)

    payment_method = models.CharField(max_length=20, default="cod")
    total = models.DecimalField(max_digits=12, decimal_places=2)
    subtotal = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
    )
    discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
    )
    shipping_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )
    coupon_code = models.CharField(max_length=40, blank=True)
    coupon_reserved = models.BooleanField(default=False)

    email = models.EmailField(blank=True)
    house_building = models.CharField(max_length=160, blank=True)
    street = models.CharField(max_length=200, blank=True)
    locality = models.CharField(max_length=160, blank=True)
    state = models.CharField(max_length=100, blank=True)
    delivery_instructions = models.CharField(max_length=500, blank=True)
    # Snapshot of the pin the customer dropped, so later address edits never move an existing order.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    cancel_reason = models.CharField(
        max_length=300,
        blank=True,
        default="")

    payment_status = models.CharField(
        max_length=20,
        default="pending",
        db_index=True,
    )
    payment_reference = models.CharField(max_length=120, blank=True)
    razorpay_order_id = models.CharField(
        max_length=120,
        blank=True,
        db_index=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def code(self):
        return f"ORD-{self.pk:06d}"


class OrderItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        PROCESSING = "processing", "Processing"
        SHIPPED = "shipped", "Shipped"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for Delivery"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        related_name="order_items",
    )
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="sales",
    )

    # Product snapshots preserve order history.
    name = models.CharField(max_length=160)
    # The chosen option, copied so the order still reads correctly if the seller later edits or removes it.
    variant = models.ForeignKey(ProductVariant, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    variant_label = models.CharField(max_length=60, blank=True)
    image_url = models.URLField(max_length=500, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()

    # Festival-offer snapshot: what the list price was and which sale gave the discount.
    list_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    offer_name = models.CharField(max_length=80, blank=True)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    # Cancellation and refund details (filled in when the item is cancelled).
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.CharField(max_length=10, blank=True)  # "customer", "seller", "admin" or "system"
    cancel_reason = models.CharField(max_length=80, blank=True, default="")
    cancel_note = models.CharField(max_length=300, blank=True)
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    refund_reference = models.CharField(max_length=120, blank=True)

    # The seller's commission rate (%) on the day this order was placed. Changing a seller's rate later never
    # rewrites what they earned on orders that already exist.
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    # Latest status update time.
    status_updated_at = models.DateTimeField(auto_now=True)

    # Timestamps for the order-tracking timeline.
    confirmed_at = models.DateTimeField(null=True, blank=True)
    processing_at = models.DateTimeField(null=True, blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True)
    out_for_delivery_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]

    @property
    def line_total(self):
        return self.price * self.quantity


class Coupon(models.Model):
    class DiscountType(models.TextChoices):
        PERCENTAGE = "percentage", "Percentage"
        FIXED = "fixed", "Fixed amount"

    code = models.CharField(max_length=40, unique=True)
    discount_type = models.CharField(
        max_length=12,
        choices=DiscountType.choices,
    )
    discount_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
    )
    minimum_order_value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    usage_count = models.PositiveIntegerField(default=0)
    reserved_count = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="coupons",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["code", "is_active"],
                name="shop_coupon_code_active_idx",
            )
        ]

    def __str__(self):
        return self.code


class ShippingAddress(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="shipping_addresses",
    )
    label = models.CharField(max_length=50, default="Home")
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True)

    house_building = models.CharField(max_length=160)
    street = models.CharField(max_length=200)
    locality = models.CharField(max_length=160)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=10)

    delivery_instructions = models.CharField(max_length=500, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_default = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "-updated_at"]


class SellerNotification(models.Model):
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="seller_notifications",
    )
    title = models.CharField(max_length=160)
    message = models.CharField(max_length=500)

    order = models.ForeignKey(
        Order,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="seller_notifications",
    )

    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class PushSubscription(models.Model):
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    endpoint = models.URLField(max_length=1000)
    endpoint_hash = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
    )
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        self.endpoint_hash = hashlib.sha256(
            self.endpoint.encode("utf-8")
        ).hexdigest()
        super().save(*args, **kwargs)


class OrderEmailNotification(models.Model):
    class Event(models.TextChoices):
        SELLER_NEW_ORDER = "seller_new_order", "Seller new order"
        SELLER_ORDER_CANCELLED = "seller_order_cancelled", "Seller order cancelled"
        ORDER_PLACED = "order_placed", "Order placed"
        PAYMENT_SUCCESSFUL = "payment_successful", "Payment successful"
        ORDER_CONFIRMED = "order_confirmed", "Order confirmed"
        ORDER_SHIPPED = "order_shipped", "Order shipped"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
        ORDER_DELIVERED = "order_delivered", "Order delivered"
        ORDER_CANCELLED = "order_cancelled", "Order cancelled"

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="email_notifications",
    )
    event = models.CharField(
        max_length=30,
        choices=Event.choices,
    )
    recipient_email = models.EmailField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["order", "event", "recipient_email"],
                name="uniq_order_email_event_recipient",
            )
        ]


class Review(models.Model):
    """A customer's rating of a product. Only people who received the product can write one."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    # The delivered purchase that earned the right to review (kept for the "Verified purchase" badge).
    order_item = models.ForeignKey(OrderItem, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviews")
    rating = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=100, blank=True)
    body = models.TextField(max_length=2000, blank=True)
    # Set by an admin from the moderation queue; hidden reviews never show or count towards the rating.
    is_hidden = models.BooleanField(default=False, db_index=True)
    hidden_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "product"], name="uniq_review_user_product"),
            models.CheckConstraint(condition=models.Q(rating__gte=1, rating__lte=5), name="review_rating_1_to_5"),
        ]
        indexes = [models.Index(fields=["product", "is_hidden", "-created_at"], name="review_product_visible_idx")]

    def __str__(self):
        return f"{self.rating}★ on product {self.product_id} by user {self.user_id}"


class CustomerNotification(models.Model):
    """In-app notification for a customer (order updates, returns, back-in-stock)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=20, default="info")  # order | return | stock | info
    title = models.CharField(max_length=160)
    message = models.CharField(max_length=500, blank=True)
    link = models.CharField(max_length=200, blank=True)  # in-app path, e.g. /orders
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "is_read", "-created_at"], name="custnotif_user_read_idx")]


class StockAlert(models.Model):
    """'Tell me when this is back in stock.' Cleared once the customer has been told."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="stock_alerts")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="stock_alerts")
    created_at = models.DateTimeField(auto_now_add=True)
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="uniq_stock_alert_user_product")]


class ReturnRequest(models.Model):
    """A customer's request to return a delivered item for a refund, or to get a replacement."""

    class Kind(models.TextChoices):
        REFUND = "refund", "Return for refund"
        REPLACEMENT = "replacement", "Replacement"

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        RECEIVED = "received", "Item received"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Reason(models.TextChoices):
        DAMAGED = "damaged", "Arrived damaged"
        DEFECTIVE = "defective", "Not working / defective"
        WRONG_ITEM = "wrong_item", "Wrong item received"
        NOT_AS_DESCRIBED = "not_as_described", "Not as described"
        NO_LONGER_NEEDED = "no_longer_needed", "No longer needed"
        OTHER = "other", "Other"

    # Requests in these states keep the item locked: the customer cannot file another one for it.
    OPEN_STATES = ("requested", "approved", "received")

    order_item = models.ForeignKey(OrderItem, on_delete=models.CASCADE, related_name="returns")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="return_requests")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.REFUND)
    reason = models.CharField(max_length=20, choices=Reason.choices)
    note = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    seller_note = models.CharField(max_length=500, blank=True)
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    refund_reference = models.CharField(max_length=120, blank=True)
    # Cash-on-delivery refunds: where the customer wants the money sent (SmartCart has the cash, so SmartCart pays it back).
    payout_method = models.CharField(max_length=8, blank=True)   # "upi" or "bank"
    payout_details = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["order_item"],
                condition=models.Q(status__in=["requested", "approved", "received"]),
                name="one_open_return_per_item",
            )
        ]

    def __str__(self):
        return f"Return #{self.pk} ({self.kind}, {self.status})"


class Refund(models.Model):
    """One money-back to a customer's original payment method, tracked from request to gateway confirmation.

    Cancelling an order never waits for the payment gateway: a refund row is saved with the cancellation, and a
    background step (and a retry job) sends it to Razorpay. So a gateway outage can delay a refund but never lose it,
    and a refund is never sent twice.
    """

    class Kind(models.TextChoices):
        CANCELLATION = "cancellation", "Order cancellation"
        RETURN = "return", "Return"
        LATE_PAYMENT = "late_payment", "Payment received for a cancelled order"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENDING = "sending", "Sending to gateway"
        PROCESSED = "processed", "Accepted by gateway"
        FAILED = "failed", "Failed, will retry"
        NEEDS_ATTENTION = "needs_attention", "Needs attention"
        # Cash-on-delivery refunds are paid by SmartCart by hand (UPI or bank transfer), not through the gateway.
        AWAITING_DETAILS = "awaiting_details", "Waiting for the customer's UPI or bank details"
        TO_PAY = "to_pay", "Ready to pay"
        # Online-payment refunds wait here until an admin approves them (see PlatformSetting.online_refunds_need_approval).
        AWAITING_ADMIN = "awaiting_admin", "Waiting for admin approval"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="refunds")
    kind = models.CharField(max_length=14, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True)
    payment_id = models.CharField(max_length=120, blank=True)
    gateway_refund_id = models.CharField(max_length=120, blank=True)
    simulated = models.BooleanField(default=False)  # Razorpay Test Mode only
    method = models.CharField(max_length=8, default="gateway")  # "gateway" (Razorpay) or "manual" (SmartCart pays the customer)
    payout_method = models.CharField(max_length=8, blank=True)  # manual refunds: "upi" or "bank"
    payout_details = models.CharField(max_length=200, blank=True)
    reminded_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=300, blank=True)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    items = models.ManyToManyField(OrderItem, blank=True, related_name="refunds")
    return_request = models.ForeignKey("ReturnRequest", null=True, blank=True, on_delete=models.SET_NULL, related_name="refunds")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status", "next_attempt_at"], name="shop_refund_status_c475a0_idx")]

    @property
    def reference(self):
        """The id we put on the gateway request so an unsure request can be checked later instead of repeated."""
        return f"smartcart-refund-{self.pk}"


class WebhookEvent(models.Model):
    """Every webhook Razorpay sent us: proves it is wired up, and stops a repeated delivery being applied twice."""

    event_id = models.CharField(max_length=120, unique=True)
    event = models.CharField(max_length=60)
    outcome = models.CharField(max_length=40, blank=True)
    error = models.CharField(max_length=300, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at", "-id"]


class JobRun(models.Model):
    """The latest runs of the background jobs, so you can see they are really running."""

    name = models.CharField(max_length=60, db_index=True)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    ok = models.BooleanField(default=True)
    summary = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]
