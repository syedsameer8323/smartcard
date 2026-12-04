from django.conf import settings
from django.db import models
from django.db.models import Exists, OuterRef


class VehicleType(models.TextChoices):
    BIKE = "bike", "Motorbike"
    SCOOTER = "scooter", "Scooter"
    BICYCLE = "bicycle", "Bicycle"
    VAN = "van", "Van"


class PartnerApproval(models.TextChoices):
    PENDING = "pending", "Pending review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Not approved"


class DeliveryPartner(models.Model):
    """Profile of a user with the `delivery` role. Created by an admin, or by the public "become a partner" form (then reviewed)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="delivery_profile")
    phone = models.CharField(max_length=20)
    vehicle_type = models.CharField(max_length=10, choices=VehicleType.choices, default=VehicleType.BIKE)
    vehicle_number = models.CharField(max_length=20, blank=True)
    # "On duty" switch the partner controls. Only on-duty partners can be assigned new shipments.
    is_available = models.BooleanField(default=True)
    # Applicants start as "pending"; admin-created and older partners are approved. Only approved partners can take deliveries.
    approval = models.CharField(max_length=10, choices=PartnerApproval.choices, default=PartnerApproval.APPROVED, db_index=True)
    approval_note = models.CharField(max_length=300, blank=True)
    # Admin-created accounts get a temporary password the partner must replace before working.
    must_change_password = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["user__name"]

    def __str__(self):
        return f"{self.user.name} ({self.vehicle_type})"


class ShipmentStatus(models.TextChoices):
    AWAITING_PARTNER = "awaiting_partner", "Awaiting partner"
    ASSIGNED = "assigned", "Assigned"
    OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
    DELIVERED = "delivered", "Delivered"
    CANCELLED = "cancelled", "Cancelled"


ACTIVE_STATUSES = (
    ShipmentStatus.AWAITING_PARTNER,
    ShipmentStatus.ASSIGNED,
    ShipmentStatus.OUT_FOR_DELIVERY,
)


class ShipmentQuerySet(models.QuerySet):
    def live(self):
        """Shipments that still have at least one item that has not been cancelled."""
        from shop.models import OrderItem

        alive = OrderItem.objects.filter(shipments=OuterRef("pk")).exclude(status="cancelled")
        return self.annotate(_has_live=Exists(alive)).filter(_has_live=True)

    def active(self):
        return self.filter(status__in=ACTIVE_STATUSES)


class Shipment(models.Model):
    """One seller's parcel for one order: what a delivery partner carries to the customer."""

    order = models.ForeignKey("shop.Order", on_delete=models.CASCADE, related_name="shipments")
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="shipments")
    items = models.ManyToManyField("shop.OrderItem", related_name="shipments")
    partner = models.ForeignKey(DeliveryPartner, null=True, blank=True, on_delete=models.SET_NULL, related_name="shipments")
    status = models.CharField(
        max_length=20, choices=ShipmentStatus.choices, default=ShipmentStatus.AWAITING_PARTNER, db_index=True
    )

    # Snapshots, so later profile/address edits never move a parcel that is already on the road.
    pickup_address = models.CharField(max_length=300, blank=True)
    pickup_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    pickup_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    dest_address = models.CharField(max_length=500, blank=True)
    dest_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    dest_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    eta = models.DateTimeField(null=True, blank=True)

    # The customer reads this out at the door; the partner types it in to complete the delivery.
    # What the partner earns for this parcel, fixed when it is delivered (from the platform setting at that moment).
    partner_fee = models.DecimalField(max_digits=8, decimal_places=2, default=0)

    delivery_otp = models.CharField(max_length=6)
    otp_attempts = models.PositiveSmallIntegerField(default=0)

    # Latest position, denormalised from LocationPing so polling never scans the ping table.
    last_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_ping_at = models.DateTimeField(null=True, blank=True)
    last_ping_simulated = models.BooleanField(default=False)

    assigned_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ShipmentQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["partner", "status"], name="delivery_ship_partner_idx")]

    def __str__(self):
        return f"Shipment #{self.pk} for {self.order.code} ({self.status})"

    @property
    def code(self):
        return f"SHP-{self.pk:06d}"


class LocationPing(models.Model):
    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="pings")
    lat = models.DecimalField(max_digits=9, decimal_places=6)
    lng = models.DecimalField(max_digits=9, decimal_places=6)
    accuracy_m = models.FloatField(null=True, blank=True)
    is_simulated = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["shipment", "-created_at"], name="delivery_ping_ship_time_idx")]


class ServiceablePincode(models.Model):
    """A PIN code the marketplace delivers to, with its usual delivery time.

    While NO active rows exist the whole country counts as serviceable with the default
    estimate (see delivery/pincode.py), so the feature is harmless until an admin sets it up.
    """

    pincode = models.CharField(max_length=6, unique=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    min_days = models.PositiveSmallIntegerField(default=2)
    max_days = models.PositiveSmallIntegerField(default=4)
    cod_available = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pincode"]

    def __str__(self):
        return f"{self.pincode} {self.city}".strip()
