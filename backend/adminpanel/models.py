from decimal import Decimal

from django.conf import settings
from django.db import models


class AdminLevel(models.TextChoices):
    SUPER = "super", "Super admin"
    SUPPORT = "support", "Support staff"


class AdminAccess(models.Model):
    """Permission level of an admin account. Admins without a row are treated as super admins."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="admin_access")
    level = models.CharField(max_length=10, choices=AdminLevel.choices, default=AdminLevel.SUPER)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user_id}: {self.level}"


class PlatformSetting(models.Model):
    """Single-row store settings (always pk=1). Shipping is always free for customers; SmartCart pays for delivery."""

    shipping_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    # Orders at or above this amount (after discounts) ship free. 0 means no free-shipping threshold.
    free_shipping_above = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    # Product prices already include GST; this rate is only used to show the GST portion.
    gst_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    # Days after delivery during which a customer may ask to return / replace an item. 0 turns returns off.
    return_window_days = models.PositiveSmallIntegerField(default=7)
    # Paid to the delivery partner for each parcel they deliver.
    delivery_partner_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("40.00"))
    # Parcels going further than this (pickup to drop) are shipped by courier instead of a local rider.
    local_delivery_km = models.PositiveSmallIntegerField(default=40)
    # When a seller marks a parcel ready, try to give it to the nearest free rider automatically.
    auto_assign_partners = models.BooleanField(default=False)
    # Revenue model: a flat amount taken from the seller's earnings for each parcel SmartCart delivers
    # (on top of the commission). 0 means delivery is paid for by commission alone.
    seller_logistics_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    # Refunds to online payments wait for an admin to approve them (like cash-on-delivery refunds wait to be paid).
    # Turn this off to send them to Razorpay automatically.
    online_refunds_need_approval = models.BooleanField(default=True)
    # Important in-app notifications are also sent by email (see shop/notification_emails.py).
    email_notifications_enabled = models.BooleanField(default=True)
    email_admin_alerts = models.BooleanField(default=True)   # include emails to admin accounts (approvals, failed refunds ...)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def shipping_for(self, amount):
        """SmartCart promises free shipping: customers are never charged for delivery.

        (The old shipping_fee / free_shipping_above columns are kept only so existing data and migrations stay valid.)
        """
        return Decimal("0.00")


class Banner(models.Model):
    title = models.CharField(max_length=100)
    subtitle = models.CharField(max_length=160, blank=True)
    image_url = models.URLField(max_length=500)
    link_url = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "-created_at"]

    def __str__(self):
        return self.title


class SellerPayout(models.Model):
    """Money the marketplace has paid out to a seller (bank transfer etc.), recorded by an admin."""

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="payouts")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=120, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class SupportTicket(models.Model):
    class Category(models.TextChoices):
        ORDER = "order", "Order"
        PAYMENT = "payment", "Payment"
        REFUND = "refund", "Refund"
        SELLER = "seller", "Seller"
        DELIVERY = "delivery", "Delivery"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PENDING = "pending", "Waiting for customer"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="support_tickets")
    order = models.ForeignKey("shop.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="support_tickets")
    subject = models.CharField(max_length=160)
    category = models.CharField(max_length=10, choices=Category.choices, default=Category.OTHER)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"#{self.pk} {self.subject}"


class TicketMessage(models.Model):
    ticket = models.ForeignKey(SupportTicket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    is_staff = models.BooleanField(default=False)
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
