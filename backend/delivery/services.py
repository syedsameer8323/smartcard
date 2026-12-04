"""All shipment state changes live here so views stay thin and the rules stay in one place."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from shop.models import Order, OrderItem, SellerNotification
from shop.notifications import notify_safely
from shop.serializers import BusinessError
from shop.status import move_items
from users.models import SellerProfile

from .geo import estimate_eta, haversine_km
from .models import ACTIVE_STATUSES, DeliveryPartner, LocationPing, Shipment, ShipmentStatus

OTP_MAX_ATTEMPTS = getattr(settings, "DELIVERY_OTP_MAX_ATTEMPTS", 5)
MIN_PING_GAP = timedelta(seconds=2)


def new_otp():
    return f"{secrets.randbelow(10**6):06d}"


def _address_line(order):
    parts = [order.house_building, order.street, order.locality, order.city, order.state, order.postal_code]
    return ", ".join(p for p in parts if p) or order.address


@transaction.atomic
def ensure_shipment(order, seller, items):
    """Called when a seller marks items shipped. Reuses a shipment that has not left yet."""
    items = [i for i in items if i.status != "cancelled"]
    if not items:
        return None
    shipment = (
        Shipment.objects.select_for_update()
        .filter(order=order, seller=seller, status__in=(ShipmentStatus.AWAITING_PARTNER, ShipmentStatus.ASSIGNED))
        .first()
    )
    if shipment is None:
        profile = SellerProfile.objects.filter(user=seller).first() if seller else None
        shipment = Shipment.objects.create(
            order=order,
            seller=seller,
            pickup_address=getattr(profile, "pickup_address", "") or "",
            pickup_lat=getattr(profile, "pickup_lat", None),
            pickup_lng=getattr(profile, "pickup_lng", None),
            dest_address=_address_line(order),
            dest_lat=order.latitude,
            dest_lng=order.longitude,
            delivery_otp=new_otp(),
        )
    shipment.items.add(*items)
    return shipment


def item_is_in_shipment(item):
    return item.shipments.exclude(status=ShipmentStatus.CANCELLED).exists()


def _live_items(shipment):
    return list(shipment.items.exclude(status="cancelled").select_for_update())


@transaction.atomic
def assign_partner(shipment_id, partner_id, *, seller=None):
    """Assign (or reassign, before departure) a partner. `seller` limits the shipment to that seller's own."""
    qs = Shipment.objects.select_for_update()
    if seller is not None:
        qs = qs.filter(seller=seller)
    shipment = qs.filter(pk=shipment_id).first()
    if shipment is None:
        raise BusinessError("Shipment not found.")
    if shipment.status not in (ShipmentStatus.AWAITING_PARTNER, ShipmentStatus.ASSIGNED):
        raise BusinessError("This shipment has already left; it can no longer be reassigned.")
    partner = DeliveryPartner.objects.select_related("user").filter(pk=partner_id).first()
    if partner is None or not partner.user.is_active:
        raise BusinessError("Choose an active delivery partner.")
    if partner.approval != "approved":
        raise BusinessError(f"{partner.user.name} has not been approved as a delivery partner yet.")
    if not partner.is_available:
        raise BusinessError(f"{partner.user.name} is off duty right now.")
    if not _live_items(shipment):
        shipment.status = ShipmentStatus.CANCELLED
        shipment.save(update_fields=["status", "updated_at"])
        raise BusinessError("Every item in this shipment was cancelled.")
    shipment.partner = partner
    shipment.status = ShipmentStatus.ASSIGNED
    shipment.assigned_at = timezone.now()
    shipment.save(update_fields=["partner", "status", "assigned_at", "updated_at"])
    notify_safely(partner.user, "delivery", "New delivery assigned", f"Order {shipment.order.code} is ready for pickup.", "/delivery")
    return shipment


def _locked_for_partner(shipment_id, user):
    shipment = (
        Shipment.objects.select_for_update()
        .filter(pk=shipment_id, partner__user=user)
        .first()
    )
    if shipment is None:
        raise BusinessError("Shipment not found.")
    return shipment


@transaction.atomic
def start_delivery(shipment_id, user):
    shipment = _locked_for_partner(shipment_id, user)
    if shipment.status != ShipmentStatus.ASSIGNED:
        raise BusinessError("Only an assigned shipment can be started.")
    items = _live_items(shipment)
    if not items:
        shipment.status = ShipmentStatus.CANCELLED
        shipment.save(update_fields=["status", "updated_at"])
        raise BusinessError("Every item in this shipment was cancelled.")
    order = Order.objects.select_for_update().get(pk=shipment.order_id)
    move_items(order, items, "out_for_delivery")
    now = timezone.now()
    shipment.status = ShipmentStatus.OUT_FOR_DELIVERY
    shipment.started_at = now
    # Until the first real ping, estimate from the pickup point.
    shipment.eta = estimate_eta(shipment.pickup_lat, shipment.pickup_lng, shipment.dest_lat, shipment.dest_lng, now=now)
    shipment.save(update_fields=["status", "started_at", "eta", "updated_at"])
    return shipment


def _validate_coords(lat, lng):
    try:
        lat, lng = round(float(lat), 6), round(float(lng), 6)
    except (TypeError, ValueError):
        raise BusinessError("Latitude and longitude must be numbers.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise BusinessError("Location is out of range.")
    return lat, lng


@transaction.atomic
def record_ping(shipment_id, user, lat, lng, *, accuracy=None, simulated=False):
    """Store a GPS ping. Returns (shipment, stored). Pings arriving faster than every 2s are ignored."""
    lat, lng = _validate_coords(lat, lng)
    if simulated and not getattr(settings, "DELIVERY_ALLOW_SIMULATION", False):
        raise BusinessError("Demo route simulation is turned off on this server.")
    shipment = _locked_for_partner(shipment_id, user)
    if shipment.status != ShipmentStatus.OUT_FOR_DELIVERY:
        raise BusinessError("Start the delivery before sharing your location.")
    now = timezone.now()
    if shipment.last_ping_at and now - shipment.last_ping_at < MIN_PING_GAP:
        return shipment, False

    speed = None
    if shipment.last_lat is not None and shipment.last_ping_at:
        seconds = (now - shipment.last_ping_at).total_seconds()
        if seconds >= MIN_PING_GAP.total_seconds():
            speed = haversine_km(shipment.last_lat, shipment.last_lng, lat, lng) / (seconds / 3600)

    try:
        accuracy = float(accuracy) if accuracy is not None else None
    except (TypeError, ValueError):
        accuracy = None
    LocationPing.objects.create(shipment=shipment, lat=lat, lng=lng, accuracy_m=accuracy, is_simulated=simulated)
    shipment.last_lat, shipment.last_lng = lat, lng
    shipment.last_ping_at = now
    shipment.last_ping_simulated = simulated
    shipment.eta = estimate_eta(lat, lng, shipment.dest_lat, shipment.dest_lng, speed_kmh=speed, now=now)
    shipment.save(update_fields=["last_lat", "last_lng", "last_ping_at", "last_ping_simulated", "eta", "updated_at"])
    return shipment, True


class _WrongOtp(Exception):
    pass


@transaction.atomic
def _complete(shipment_id, user, otp):
    shipment = _locked_for_partner(shipment_id, user)
    if shipment.status != ShipmentStatus.OUT_FOR_DELIVERY:
        raise BusinessError("This shipment is not out for delivery.")
    if shipment.otp_attempts >= OTP_MAX_ATTEMPTS:
        raise BusinessError("Too many wrong codes. Contact SmartCart support to reset the delivery code.")
    if not secrets.compare_digest(str(otp or "").strip(), shipment.delivery_otp):
        raise _WrongOtp()
    items = _live_items(shipment)
    order = Order.objects.select_for_update().get(pk=shipment.order_id)
    move_items(order, items, "delivered")
    shipment.status = ShipmentStatus.DELIVERED
    shipment.delivered_at = timezone.now()
    from adminpanel.models import PlatformSetting
    shipment.partner_fee = PlatformSetting.load().delivery_partner_fee if shipment.partner_id else 0
    shipment.eta = None
    shipment.save(update_fields=["status", "delivered_at", "partner_fee", "eta", "updated_at"])
    if shipment.seller_id:
        SellerNotification.objects.create(
            seller_id=shipment.seller_id,
            order=order,
            title="Delivered",
            message=f"Order {order.code} was delivered to the customer.",
        )
    return shipment


def complete_delivery(shipment_id, user, otp):
    """Verify the customer's OTP and close the delivery.

    The wrong-code counter is saved outside the transaction that gets rolled back by the error,
    otherwise the lockout would never take effect.
    """
    try:
        return _complete(shipment_id, user, otp)
    except _WrongOtp:
        Shipment.objects.filter(pk=shipment_id).update(otp_attempts=F("otp_attempts") + 1)
        used = Shipment.objects.values_list("otp_attempts", flat=True).get(pk=shipment_id)
        left = OTP_MAX_ATTEMPTS - used
        raise BusinessError(
            "That code is not correct." + (f" {left} attempt(s) left." if left > 0 else " The code is now locked.")
        )


@transaction.atomic
def reset_otp(shipment_id):
    shipment = Shipment.objects.select_for_update().filter(pk=shipment_id).first()
    if shipment is None:
        raise BusinessError("Shipment not found.")
    if shipment.status not in ACTIVE_STATUSES:
        raise BusinessError("This shipment is already closed.")
    shipment.delivery_otp = new_otp()
    shipment.otp_attempts = 0
    shipment.save(update_fields=["delivery_otp", "otp_attempts", "updated_at"])
    return shipment
