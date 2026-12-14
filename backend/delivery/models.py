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
    # Where the partner works from. Sellers only see partners whose area covers the pickup point,
    # so a Hyderabad rider is never asked to collect a parcel from another state.
    base_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    base_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    base_label = models.CharField(max_length=120, blank=True)
    radius_km = models.PositiveSmallIntegerField(default=25)
    # Set = this is one seller's private rider (paid by that seller, only assignable by them). Empty = SmartCart's own pool.
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="own_riders")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["user__name"]

    def __str__(self):
        return f"{self.user.name} ({self.vehicle_type})"


class ManagedBy(models.TextChoices):
    PLATFORM = "platform", "SmartCart rider"   # SmartCart pays the rider
    SELLER = "seller", "Seller's own rider"    # legacy only: new deliveries are all managed by SmartCart
    COURIER = "courier", "Courier"             # SmartCart books and pays the courier


class ShipmentMode(models.TextChoices):
    LOCAL = "local", "Local rider"      # pickup and drop are close enough for one of our delivery partners
    COURIER = "courier", "Courier"      # too far, or no rider nearby: SmartCart books a courier


class ShipmentStatus(models.TextChoices):
    AWAITING_PARTNER = "awaiting_partner", "Awaiting partner"
    ASSIGNED = "assigned", "Assigned"
    OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
    IN_TRANSIT = "in_transit", "Shipped by courier"
    DELIVERED = "delivered", "Delivered"
    CANCELLED = "cancelled", "Cancelled"
    FAILED_ATTEMPT = "failed_attempt", "Delivery attempt failed"   # rider still has the parcel; SmartCart decides: retry or return
    RETURNING = "returning", "Returning to seller"
    RETURNED = "returned", "Returned to seller"


ACTIVE_STATUSES = (
    ShipmentStatus.AWAITING_PARTNER,
    ShipmentStatus.ASSIGNED,
    ShipmentStatus.OUT_FOR_DELIVERY,
    ShipmentStatus.IN_TRANSIT,
    ShipmentStatus.FAILED_ATTEMPT,
    ShipmentStatus.RETURNING,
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
    # local = one of our riders does pickup + delivery; courier = seller ships it with a courier (any distance).
    mode = models.CharField(max_length=10, choices=ShipmentMode.choices, default=ShipmentMode.LOCAL, db_index=True)
    distance_km = models.DecimalField(max_digits=7, decimal_places=1, null=True, blank=True)  # pickup to drop, straight line
    pickup_source = models.CharField(max_length=10, blank=True)  # "" = seller's pin, "geocoded" = found from the address
    dest_source = models.CharField(max_length=10, blank=True)    # "" = customer's pin, "geocoded" = found from the address
    geo_tried_at = models.DateTimeField(null=True, blank=True)
    courier_name = models.CharField(max_length=60, blank=True)
    tracking_number = models.CharField(max_length=60, blank=True)
    tracking_url = models.URLField(max_length=300, blank=True)
    expected_delivery = models.DateField(null=True, blank=True)
    courier_shipped_at = models.DateTimeField(null=True, blank=True)
    # Who pays for this delivery (see ManagedBy). Set when a rider is assigned or a courier is booked.
    managed_by = models.CharField(max_length=10, choices=ManagedBy.choices, default=ManagedBy.PLATFORM)
    # Courier delivery verification: the seller claims delivery with proof, the customer confirms (or disputes), then it completes.
    delivery_claimed_at = models.DateTimeField(null=True, blank=True)
    delivery_proof_url = models.URLField(max_length=500, blank=True)
    delivery_claim_note = models.CharField(max_length=300, blank=True)
    customer_confirmed_at = models.DateTimeField(null=True, blank=True)
    delivery_disputed_at = models.DateTimeField(null=True, blank=True)
    dispute_reason = models.CharField(max_length=300, blank=True)
    last_accuracy_m = models.FloatField(null=True, blank=True)  # GPS accuracy of the latest accepted ping
    pickup_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    pickup_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    dest_address = models.CharField(max_length=500, blank=True)
    dest_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    dest_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    eta = models.DateTimeField(null=True, blank=True)

    # --- Central delivery management -------------------------------------------------------------
    # The seller packed the parcel and handed it over for pickup. SmartCart (admin) takes it from here.
    ready_for_pickup_at = models.DateTimeField(null=True, blank=True, db_index=True)
    # What SmartCart paid the courier for this parcel, and when/how it was settled.
    courier_cost = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    courier_paid_at = models.DateTimeField(null=True, blank=True)
    courier_payment_ref = models.CharField(max_length=120, blank=True)
    # Cash on delivery: the cash the rider/courier collects must come back to SmartCart.
    cod_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cod_remitted_at = models.DateTimeField(null=True, blank=True)
    cod_remit_ref = models.CharField(max_length=120, blank=True)
    # Failed delivery: customer unavailable, wrong address, refused. The parcel goes back to the seller after the last try.
    delivery_attempts = models.PositiveSmallIntegerField(default=0)
    failure_reason = models.CharField(max_length=30, blank=True)
    failure_note = models.CharField(max_length=200, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    return_started_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    # What the seller is charged for SmartCart handling the delivery (from the platform setting when it is delivered).
    seller_fee = models.DecimalField(max_digits=8, decimal_places=2, default=0)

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


class PartnerPayout(models.Model):
    """Money SmartCart has paid to one of its own riders (bank/UPI), recorded by an admin. Owed = fees earned - payouts."""

    partner = models.ForeignKey(DeliveryPartner, on_delete=models.CASCADE, related_name="payouts")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reference = models.CharField(max_length=120, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class PickupStatus(models.TextChoices):
    AWAITING_PARTNER = "awaiting_partner", "Waiting for a rider or courier"
    ASSIGNED = "assigned", "Rider assigned"
    IN_TRANSIT = "in_transit", "On its way to the seller"
    DELIVERED = "delivered", "Reached the seller"
    FAILED_ATTEMPT = "failed_attempt", "Pickup attempt failed"
    CANCELLED = "cancelled", "Cancelled"


ACTIVE_PICKUP_STATUSES = (PickupStatus.AWAITING_PARTNER, PickupStatus.ASSIGNED, PickupStatus.IN_TRANSIT, PickupStatus.FAILED_ATTEMPT)


class ReturnPickup(models.Model):
    """Reverse logistics: collecting an approved return from the customer and carrying it back to the seller.

    Created when a seller or admin approves a return or replacement. A rider (or a courier, when it is too far)
    collects the item at the customer's address, proves the handover with the customer's pickup code, and brings it
    to the seller. The seller then confirms receipt on the return, which is what releases the refund or replacement.
    """

    return_request = models.OneToOneField("shop.ReturnRequest", on_delete=models.CASCADE, related_name="pickup")
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="return_pickups")
    partner = models.ForeignKey(DeliveryPartner, null=True, blank=True, on_delete=models.SET_NULL, related_name="return_pickups")
    status = models.CharField(max_length=20, choices=PickupStatus.choices, default=PickupStatus.AWAITING_PARTNER, db_index=True)
    mode = models.CharField(max_length=10, choices=ShipmentMode.choices, default=ShipmentMode.LOCAL, db_index=True)
    managed_by = models.CharField(max_length=10, choices=ManagedBy.choices, default=ManagedBy.PLATFORM)

    # Snapshots: collect from the customer, drop at the seller.
    customer_name = models.CharField(max_length=150, blank=True)
    customer_phone = models.CharField(max_length=30, blank=True)
    customer_address = models.CharField(max_length=500, blank=True)
    customer_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    customer_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    customer_source = models.CharField(max_length=10, blank=True)   # "" = customer's pin, "geocoded" = found from the address
    seller_address = models.CharField(max_length=300, blank=True)
    seller_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    seller_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    seller_source = models.CharField(max_length=10, blank=True)
    distance_km = models.DecimalField(max_digits=7, decimal_places=1, null=True, blank=True)
    geo_tried_at = models.DateTimeField(null=True, blank=True)

    # The customer reads this out when the rider arrives; the rider types it in to prove the item was handed over.
    pickup_code = models.CharField(max_length=6)
    code_attempts = models.PositiveSmallIntegerField(default=0)

    courier_name = models.CharField(max_length=60, blank=True)
    tracking_number = models.CharField(max_length=60, blank=True)
    tracking_url = models.URLField(max_length=300, blank=True)
    courier_cost = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    courier_paid_at = models.DateTimeField(null=True, blank=True)
    courier_payment_ref = models.CharField(max_length=120, blank=True)

    attempts = models.PositiveSmallIntegerField(default=0)
    failure_reason = models.CharField(max_length=30, blank=True)
    failure_note = models.CharField(max_length=200, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    cancel_note = models.CharField(max_length=300, blank=True)
    partner_fee = models.DecimalField(max_digits=8, decimal_places=2, default=0)

    assigned_at = models.DateTimeField(null=True, blank=True)
    picked_up_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["partner", "status"], name="delivery_pickup_partner_idx")]

    def __str__(self):
        return f"Pickup #{self.pk} for return #{self.return_request_id} ({self.status})"

    @property
    def code(self):
        return f"RTN-{self.pk:06d}"
