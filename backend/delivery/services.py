"""All shipment state changes live here so views stay thin and the rules stay in one place."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from decimal import Decimal

from django.utils import timezone

from shop.models import Order, OrderItem, SellerNotification
from shop.notifications import notify_admins_safely, notify_safely
from shop.refunds import item_net_shares
from shop.serializers import BusinessError
from shop.status import move_items
from users.models import SellerProfile

from .geo import estimate_eta, haversine_km
from .geocode import geocode_address
from .models import ACTIVE_STATUSES, DeliveryPartner, LocationPing, ManagedBy, Shipment, ShipmentMode, ShipmentStatus

OTP_MAX_ATTEMPTS = getattr(settings, "DELIVERY_OTP_MAX_ATTEMPTS", 5)
MIN_PING_GAP = timedelta(seconds=2)
GEO_RETRY = timedelta(minutes=10)
MAX_ACCURACY_M = 1500            # a fix less accurate than this (desktop Wi-Fi/IP guesses, no GPS) would put the rider on the wrong street
COURIER_AUTO_CONFIRM_DAYS = 3    # a courier delivery claim with no customer reply or dispute completes after this long
MAX_ACTIVE_PER_RIDER = 4         # auto-assign prefers riders carrying fewer parcels than this
CENT = Decimal("0.01")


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
            ready_for_pickup_at=timezone.now(),
        )
        transaction.on_commit(lambda pk=shipment.pk: parcel_ready(pk))
    shipment.items.add(*items)
    return shipment


def parcel_ready(shipment_id):
    """The seller packed a parcel. Work out where it goes, tell the admins, and (if switched on) assign a rider.

    Never raises: a failure here must not undo the seller marking the parcel ready.
    """
    import logging
    try:
        s = prepare_shipment(shipment_id)
        if s is None:
            return None
        store = _store_name(s)
        km = f" ({s.distance_km} km)" if s.distance_km is not None else ""
        notify_admins_safely("info", "Parcel ready for pickup", f"Order {s.order.code} from {store} is packed and waiting for a rider or courier{km}.", "/admin/delivery")
        from adminpanel.models import PlatformSetting
        if PlatformSetting.load().auto_assign_partners:
            _, outcome = auto_assign(s.pk)
            if outcome in ("no_partner", "courier"):
                why = "is too far for a local rider" if outcome == "courier" else "has no free rider within range"
                notify_admins_safely("info", "Book a courier", f"Order {s.order.code} {why}. Book a courier for it.", "/admin/delivery")
        return s
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("parcel_ready failed for shipment %s", shipment_id)
        return None


def _store_name(shipment):
    profile = SellerProfile.objects.filter(user_id=shipment.seller_id).first() if shipment.seller_id else None
    return (profile.store_name if profile and profile.store_name else None) or (shipment.seller.name if shipment.seller else "the seller")


def cod_due(shipment):
    """Cash this parcel must collect from the customer (0 for prepaid orders): its share of the order, after discounts."""
    order = shipment.order
    if order.payment_method != "cod":
        return Decimal("0.00")
    live = [i for i in order.items.all() if i.status != "cancelled"]
    mine = set(shipment.items.values_list("id", flat=True))
    shares = item_net_shares(order, live)
    amount = sum((shares.get(i.id, Decimal("0.00")) for i in live if i.id in mine), Decimal("0.00"))
    if live and all(i.id in mine for i in live):
        amount += order.shipping_fee or Decimal("0.00")
    return amount.quantize(CENT)


def _refresh_pickup(shipment):
    """Before a parcel leaves, pick up any change the seller made to their pickup location since it was created."""
    profile = SellerProfile.objects.filter(user_id=shipment.seller_id).first() if shipment.seller_id else None
    if profile is None:
        return
    changed = []
    if profile.pickup_lat is not None and (shipment.pickup_lat != profile.pickup_lat or shipment.pickup_lng != profile.pickup_lng):
        shipment.pickup_lat, shipment.pickup_lng, shipment.pickup_source = profile.pickup_lat, profile.pickup_lng, ""
        changed += ["pickup_lat", "pickup_lng", "pickup_source"]
    if profile.pickup_address and shipment.pickup_address != profile.pickup_address:
        shipment.pickup_address = profile.pickup_address
        changed.append("pickup_address")
    if changed:
        shipment.save(update_fields=changed + ["updated_at"])


def location_problems(shipment):
    """Plain-language problems that would send a rider to the wrong place. Empty list = both ends are clear."""
    problems = []
    if shipment.pickup_lat is None and not shipment.pickup_address:
        problems.append("the seller has not set a pickup location")
    if shipment.dest_lat is None and not shipment.dest_address:
        problems.append("the customer's delivery address is missing")
    return problems


def item_is_in_shipment(item):
    return item.shipments.exclude(status=ShipmentStatus.CANCELLED).exists()


def _live_items(shipment):
    return list(shipment.items.exclude(status="cancelled").select_for_update())


@transaction.atomic
def assign_partner(shipment_id, partner_id, *, seller=None, override=False):
    """Assign (or reassign, before departure) one of SmartCart's own riders. Admins do this; sellers only hand over the parcel."""
    qs = Shipment.objects.select_for_update()
    if seller is not None:
        qs = qs.filter(seller=seller)
    shipment = qs.filter(pk=shipment_id).first()
    if shipment is None:
        raise BusinessError("Shipment not found.")
    if shipment.status not in (ShipmentStatus.AWAITING_PARTNER, ShipmentStatus.ASSIGNED):
        raise BusinessError("This shipment has already left; it can no longer be reassigned.")
    prepare_shipment(shipment.pk)
    shipment.refresh_from_db()
    _refresh_pickup(shipment)
    if shipment.mode == ShipmentMode.COURIER:
        raise BusinessError(f"This parcel is going about {shipment.distance_km or '?'} km, too far for a local rider. Book a courier for it instead.")
    problems = location_problems(shipment)
    if problems:
        raise BusinessError("A rider can't be sent yet: " + " and ".join(problems) + ".")
    partner = DeliveryPartner.objects.select_related("user").filter(pk=partner_id).first()
    if partner is None or not partner.user.is_active:
        raise BusinessError("Choose an active delivery partner.")
    if partner.seller_id:
        raise BusinessError(f"{partner.user.name} is a seller's private rider. SmartCart now assigns its own riders only.")
    if partner.approval != "approved":
        raise BusinessError(f"{partner.user.name} has not been approved as a delivery partner yet.")
    if not partner.is_available:
        raise BusinessError(f"{partner.user.name} is off duty right now.")
    if not override and shipment.pickup_lat is not None:
        if partner.base_lat is None:
            raise BusinessError(f"{partner.user.name} has not set a working area yet, so we can't tell if the pickup is nearby.")
        km = partner_km(partner, shipment)
        if km is not None and km > partner.radius_km:
            raise BusinessError(f"{partner.user.name} works within {partner.radius_km} km of {partner.base_label or 'their base'}, but this pickup is {km:.0f} km away.")
    if not _live_items(shipment):
        shipment.status = ShipmentStatus.CANCELLED
        shipment.save(update_fields=["status", "updated_at"])
        raise BusinessError("Every item in this shipment was cancelled.")
    shipment.managed_by = ManagedBy.PLATFORM
    shipment.partner = partner
    shipment.status = ShipmentStatus.ASSIGNED
    shipment.assigned_at = timezone.now()
    shipment.save(update_fields=["partner", "managed_by", "status", "assigned_at", "updated_at"])
    notify_safely(partner.user, "delivery", "New delivery assigned", f"Pick up order {shipment.order.code} from {_store_name(shipment)}.", "/delivery")
    return shipment


def pick_partner(shipment):
    """The best free rider for a parcel: close to the pickup, and not already overloaded. None if nobody is in range."""
    candidates = eligible_partners(shipment)
    if not candidates:
        return None
    far = 10 ** 6
    candidates.sort(key=lambda pair: (pair[0].active_count >= MAX_ACTIVE_PER_RIDER, pair[1] if pair[1] is not None else far, pair[0].active_count))
    return candidates[0][0]


def auto_assign(shipment_id):
    """Give a waiting parcel to the nearest available rider.

    Returns (shipment, outcome): "assigned", "courier" (too far for riders), "no_partner" (nobody on duty in range),
    "manual" (pickup location unknown, so a person must choose) or "skipped" (already assigned or gone).
    """
    s = prepare_shipment(shipment_id)
    if s is None or s.status != ShipmentStatus.AWAITING_PARTNER:
        return s, "skipped"
    if s.mode == ShipmentMode.COURIER:
        return s, "courier"
    if s.pickup_lat is None:
        return s, "manual"
    partner = pick_partner(s)
    if partner is None:
        return s, "no_partner"
    try:
        return assign_partner(s.pk, partner.pk), "assigned"
    except BusinessError:
        return s, "manual"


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
    try:
        accuracy = float(accuracy) if accuracy is not None else None
    except (TypeError, ValueError):
        accuracy = None
    if accuracy is not None and accuracy > MAX_ACCURACY_M and not simulated:
        raise BusinessError(f"GPS signal is too weak (accurate to about {int(accuracy)} m). Move to an open area or turn on high-accuracy location.")
    now = timezone.now()
    if shipment.last_ping_at and now - shipment.last_ping_at < MIN_PING_GAP:
        return shipment, False

    speed = None
    if shipment.last_lat is not None and shipment.last_ping_at:
        seconds = (now - shipment.last_ping_at).total_seconds()
        if seconds >= MIN_PING_GAP.total_seconds():
            speed = haversine_km(shipment.last_lat, shipment.last_lng, lat, lng) / (seconds / 3600)

    LocationPing.objects.create(shipment=shipment, lat=lat, lng=lng, accuracy_m=accuracy, is_simulated=simulated)
    shipment.last_accuracy_m = accuracy
    shipment.last_lat, shipment.last_lng = lat, lng
    shipment.last_ping_at = now
    shipment.last_ping_simulated = simulated
    shipment.eta = estimate_eta(lat, lng, shipment.dest_lat, shipment.dest_lng, speed_kmh=speed, now=now)
    shipment.save(update_fields=["last_lat", "last_lng", "last_accuracy_m", "last_ping_at", "last_ping_simulated", "eta", "updated_at"])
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
    cash = cod_due(shipment) if order.payment_status == "cod_pending" else Decimal("0.00")   # before move_items marks the cash as collected
    move_items(order, items, "delivered")
    shipment.status = ShipmentStatus.DELIVERED
    shipment.delivered_at = timezone.now()
    from adminpanel.models import PlatformSetting
    setting = PlatformSetting.load()
    platform_run = bool(shipment.partner_id) and shipment.managed_by == ManagedBy.PLATFORM
    shipment.partner_fee = setting.delivery_partner_fee if platform_run else 0
    shipment.seller_fee = setting.seller_logistics_fee if platform_run else 0
    shipment.cod_amount = cash
    shipment.eta = None
    shipment.save(update_fields=["status", "delivered_at", "partner_fee", "seller_fee", "cod_amount", "eta", "updated_at"])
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


# ------------------------------------------------------------------ distance, zones and courier shipping


def prepare_shipment(shipment_id, *, force=False):
    """Fill in missing map coordinates from the addresses (free geocoder), then work out the distance.

    A parcel going further than the "local delivery distance" setting becomes a courier shipment: our riders only
    do local trips, so nobody is ever asked to drive to another state. Safe to call repeatedly; never raises.
    """
    try:
        s = Shipment.objects.select_related("order").filter(pk=shipment_id).first()
        if s is None:
            return None
        now = timezone.now()
        changed = []
        if (s.dest_lat is None or s.pickup_lat is None) and (force or s.geo_tried_at is None or now - s.geo_tried_at > GEO_RETRY):
            s.geo_tried_at = now
            changed.append("geo_tried_at")
            if s.dest_lat is None:
                found = geocode_address(s.dest_address, s.order.postal_code)
                if found:
                    s.dest_lat, s.dest_lng, s.dest_source = found[0], found[1], "geocoded"
                    changed += ["dest_lat", "dest_lng", "dest_source"]
            if s.pickup_lat is None and s.pickup_address:
                found = geocode_address(s.pickup_address, "")
                if found:
                    s.pickup_lat, s.pickup_lng, s.pickup_source = found[0], found[1], "geocoded"
                    changed += ["pickup_lat", "pickup_lng", "pickup_source"]
        if None not in (s.dest_lat, s.pickup_lat):
            km = Decimal(str(haversine_km(float(s.pickup_lat), float(s.pickup_lng), float(s.dest_lat), float(s.dest_lng)))).quantize(Decimal("0.1"))
            if km != s.distance_km:
                s.distance_km = km
                changed.append("distance_km")
            from adminpanel.models import PlatformSetting
            if s.mode == ShipmentMode.LOCAL and s.status in (ShipmentStatus.AWAITING_PARTNER, ShipmentStatus.ASSIGNED) and km > PlatformSetting.load().local_delivery_km:
                s.mode = ShipmentMode.COURIER
                changed.append("mode")
                if s.partner_id:  # it was assigned before we knew how far it goes
                    s.partner, s.assigned_at, s.status = None, None, ShipmentStatus.AWAITING_PARTNER
                    changed += ["partner", "assigned_at", "status"]
        if changed:
            s.save(update_fields=changed + ["updated_at"])
        return s
    except Exception:  # noqa: BLE001 - location look-ups are a convenience, never a reason to fail an order
        import logging
        logging.getLogger(__name__).exception("prepare_shipment failed for %s", shipment_id)
        return None


def partner_km(partner, shipment):
    """Straight-line km between the partner's base and the pickup point, or None if either is unknown."""
    if None in (partner.base_lat, partner.base_lng, shipment.pickup_lat, shipment.pickup_lng):
        return None
    return haversine_km(float(partner.base_lat), float(partner.base_lng), float(shipment.pickup_lat), float(shipment.pickup_lng))


def eligible_partners(shipment):
    """[(partner, km)] on duty, approved and working near this pickup, nearest first. Empty for courier parcels."""
    if shipment.mode == ShipmentMode.COURIER:
        return []
    from django.db.models import Count, Q
    from django.db.models import Q as _Q
    partners = (DeliveryPartner.objects.select_related("user")
                .filter(seller__isnull=True, user__is_active=True, is_available=True, approval="approved")
                .annotate(active_count=Count("shipments", filter=Q(shipments__status__in=ACTIVE_STATUSES))))
    out = []
    for p in partners:
        km = partner_km(p, shipment)
        if shipment.pickup_lat is None:   # we cannot tell where the pickup is: don't hide anyone
            out.append((p, km))
        elif km is not None and km <= p.radius_km:
            out.append((p, km))
    out.sort(key=lambda pair: (pair[1] is None, pair[1] or 0))
    return out


def _clean_courier(courier_name, tracking_number, tracking_url, expected_delivery):
    name, number, url = str(courier_name or "").strip(), str(tracking_number or "").strip(), str(tracking_url or "").strip()
    if not (2 <= len(name) <= 60):
        raise BusinessError("Enter the courier company's name.")
    if not (4 <= len(number) <= 60):
        raise BusinessError("Enter the courier's tracking number.")
    if url and not (url.lower().startswith(("http://", "https://")) and len(url) <= 300):
        raise BusinessError("The tracking link must start with http:// or https://.")
    expected = None
    if expected_delivery:
        try:
            from datetime import date
            expected = date.fromisoformat(str(expected_delivery))
        except ValueError:
            raise BusinessError("Enter the expected delivery date as YYYY-MM-DD.")
        if expected < timezone.localdate() or expected > timezone.localdate() + timedelta(days=60):
            raise BusinessError("The expected delivery date must be within the next 60 days.")
    return name, number, url, expected


def _clean_cost(value):
    if value in (None, ""):
        return Decimal("0.00")
    try:
        cost = Decimal(str(value)).quantize(CENT)
    except Exception:  # noqa: BLE001
        raise BusinessError("Enter the courier charge as a number.")
    if not (Decimal("0") <= cost <= Decimal("100000")):
        raise BusinessError("The courier charge must be between 0 and 100000.")
    return cost


@transaction.atomic
def ship_via_courier(shipment_id, *, seller=None, courier_name="", tracking_number="", tracking_url="", expected_delivery=None, courier_cost=None):
    """SmartCart books a courier for a parcel (any distance). Frees any local rider and tells the customer how to track it."""
    qs = Shipment.objects.select_for_update().select_related("order", "order__user")
    if seller is not None:
        qs = qs.filter(seller=seller)
    s = qs.filter(pk=shipment_id).first()
    if s is None:
        raise BusinessError("Shipment not found.")
    if s.status not in (ShipmentStatus.AWAITING_PARTNER, ShipmentStatus.ASSIGNED):
        raise BusinessError("This parcel has already left, so it can't be switched to a courier.")
    if not _live_items(s):
        raise BusinessError("Every item in this shipment was cancelled.")
    s.courier_name, s.tracking_number, s.tracking_url, s.expected_delivery = _clean_courier(courier_name, tracking_number, tracking_url, expected_delivery)
    s.courier_cost = _clean_cost(courier_cost)
    s.mode, s.status, s.partner, s.assigned_at, s.courier_shipped_at = ShipmentMode.COURIER, ShipmentStatus.IN_TRANSIT, None, None, timezone.now()
    s.managed_by = ManagedBy.COURIER
    # For cash on delivery the courier collects the money and must pass it back to SmartCart.
    s.cod_amount = cod_due(s) if s.order.payment_status == "cod_pending" else Decimal("0.00")
    s.save()
    from .emails import send_courier_shipped_email
    transaction.on_commit(lambda pk=s.pk: send_courier_shipped_email(pk))
    notify_safely(s.order.user, "order", "Your order is on its way by courier",
                  f"{s.courier_name}, tracking number {s.tracking_number}. Order {s.order.code}.", "/orders")
    return s


@transaction.atomic
def record_courier_payment(shipment_id, *, amount=None, reference=""):
    """SmartCart has paid the courier for this parcel. `amount` (optional) corrects the charge to the courier's final invoice."""
    s = _courier_shipment(shipment_id)
    if s.mode != ShipmentMode.COURIER or not s.courier_name:
        raise BusinessError("This parcel is not shipped by courier.")
    if s.courier_paid_at:
        raise BusinessError("The courier has already been paid for this parcel.")
    if amount not in (None, ""):
        s.courier_cost = _clean_cost(amount)
    if s.courier_cost <= 0:
        raise BusinessError("Enter what the courier charged before marking it paid.")
    s.courier_paid_at, s.courier_payment_ref = timezone.now(), str(reference or "").strip()[:120]
    s.save(update_fields=["courier_cost", "courier_paid_at", "courier_payment_ref", "updated_at"])
    return s


@transaction.atomic
def record_cod_remittance(shipment_id, *, reference=""):
    """The rider or courier handed the cash they collected for this parcel back to SmartCart."""
    s = _courier_shipment(shipment_id)
    if s.status != ShipmentStatus.DELIVERED or s.cod_amount <= 0:
        raise BusinessError("There is no cash to receive for this parcel.")
    if s.cod_remitted_at:
        raise BusinessError("This cash has already been received.")
    s.cod_remitted_at, s.cod_remit_ref = timezone.now(), str(reference or "").strip()[:120]
    s.save(update_fields=["cod_remitted_at", "cod_remit_ref", "updated_at"])
    return s


def _finish_courier(s, how):
    """Complete a courier delivery: items delivered, customer told. No OTP and no rider fee on this path."""
    order = Order.objects.select_for_update().get(pk=s.order_id)
    if order.payment_status == "cod_pending":
        s.cod_amount = cod_due(s)   # before move_items marks the cash as collected; the courier now owes SmartCart this money
    from adminpanel.models import PlatformSetting
    s.seller_fee = PlatformSetting.load().seller_logistics_fee
    move_items(order, _live_items(s), "delivered")
    s.status, s.delivered_at, s.partner_fee = ShipmentStatus.DELIVERED, timezone.now(), 0
    s.save(update_fields=["status", "delivered_at", "partner_fee", "seller_fee", "cod_amount", "updated_at"])
    notify_safely(order.user, "order", "Your order was delivered", f"Order {order.code} has been delivered ({how}).", "/orders")
    if s.seller_id:
        SellerNotification.objects.create(seller_id=s.seller_id, order=order, title="Courier delivery confirmed", message=f"Order {order.code}: {how}.")
    return s


def _courier_shipment(shipment_id, *, seller=None, customer=None):
    qs = Shipment.objects.select_for_update().select_related("order", "order__user")
    if seller is not None:
        qs = qs.filter(seller=seller)
    if customer is not None:
        qs = qs.filter(order__user=customer)
    s = qs.filter(pk=shipment_id).first()
    if s is None:
        raise BusinessError("Shipment not found.")
    return s


@transaction.atomic
def courier_claim_delivered(shipment_id, *, seller=None, proof_url, note=""):
    """SmartCart reports that the courier delivered it. Needs proof; the customer then confirms (or disputes), or it completes by itself."""
    s = _courier_shipment(shipment_id, seller=seller)
    if s.status != ShipmentStatus.IN_TRANSIT:
        raise BusinessError("Only a parcel that is in transit with a courier can be reported as delivered.")
    if s.delivery_claimed_at and not s.delivery_disputed_at:
        raise BusinessError("You already reported this delivery. We're waiting for the customer to confirm.")
    proof_url, note = str(proof_url or "").strip(), str(note or "").strip()[:300]
    if not (proof_url.lower().startswith("https://") and len(proof_url) <= 500):
        raise BusinessError("Add proof of delivery: upload a screenshot of the courier's delivered status or the signed receipt.")
    s.delivery_claimed_at, s.delivery_proof_url, s.delivery_claim_note = timezone.now(), proof_url, note
    s.delivery_disputed_at, s.dispute_reason, s.customer_confirmed_at = None, "", None
    s.save(update_fields=["delivery_claimed_at", "delivery_proof_url", "delivery_claim_note", "delivery_disputed_at", "dispute_reason", "customer_confirmed_at", "updated_at"])
    notify_safely(s.order.user, "order", "Did you receive your order?",
                  f"{s.courier_name} shows order {s.order.code} as delivered. Please confirm, or tell us if it hasn't arrived.", f"/orders/{s.order_id}/track")
    return s


@transaction.atomic
def customer_confirm_courier(shipment_id, *, customer):
    s = _courier_shipment(shipment_id, customer=customer)
    if s.status != ShipmentStatus.IN_TRANSIT or not s.delivery_claimed_at:
        raise BusinessError("There is no delivery waiting for your confirmation.")
    s.customer_confirmed_at = timezone.now()
    s.save(update_fields=["customer_confirmed_at", "updated_at"])
    return _finish_courier(s, "confirmed by the customer")


@transaction.atomic
def customer_dispute_courier(shipment_id, *, customer, reason):
    s = _courier_shipment(shipment_id, customer=customer)
    if s.status != ShipmentStatus.IN_TRANSIT or not s.delivery_claimed_at:
        raise BusinessError("There is no delivery to dispute.")
    reason = str(reason or "").strip()
    if not (5 <= len(reason) <= 300):
        raise BusinessError("Tell us what happened (5 to 300 characters).")
    s.delivery_disputed_at, s.dispute_reason = timezone.now(), reason
    s.save(update_fields=["delivery_disputed_at", "dispute_reason", "updated_at"])
    from shop.notifications import notify_admins_safely
    notify_admins_safely("info", "Courier delivery disputed", f"Order {s.order.code}: the customer says it hasn't arrived.", "/admin/delivery")
    if s.seller_id:
        notify_safely(s.seller, "info", "Customer disputed a courier delivery", f"Order {s.order.code}: {reason}", "/seller/deliveries")
    return s


@transaction.atomic
def admin_resolve_courier(shipment_id, *, outcome, note=""):
    """An admin settles a delivery dispute: it was delivered, or it was not (and goes back to being in transit)."""
    s = _courier_shipment(shipment_id)
    if s.status != ShipmentStatus.IN_TRANSIT:
        raise BusinessError("This parcel is not in transit.")
    if outcome == "delivered":
        return _finish_courier(s, "confirmed by SmartCart after review")
    if outcome != "not_delivered":
        raise BusinessError("outcome must be delivered or not_delivered.")
    s.delivery_claimed_at, s.delivery_proof_url, s.delivery_claim_note = None, "", ""
    s.delivery_disputed_at, s.dispute_reason, s.customer_confirmed_at = None, "", None
    s.save(update_fields=["delivery_claimed_at", "delivery_proof_url", "delivery_claim_note", "delivery_disputed_at", "dispute_reason", "customer_confirmed_at", "updated_at"])
    msg = str(note or "").strip()[:200] or "The delivery claim was rejected after review."
    if s.seller_id:
        notify_safely(s.seller, "info", "Courier delivery claim rejected", f"Order {s.order.code}: {msg}", "/seller/deliveries")
    notify_safely(s.order.user, "order", "We're following up on your parcel", f"Order {s.order.code} is still marked as in transit with {s.courier_name}.", f"/orders/{s.order_id}/track")
    return s


def finalize_due_courier_claims():
    """Complete courier deliveries the customer never answered (and nobody disputed) after COURIER_AUTO_CONFIRM_DAYS."""
    due = list(Shipment.objects.filter(status=ShipmentStatus.IN_TRANSIT, delivery_claimed_at__lte=timezone.now() - timedelta(days=COURIER_AUTO_CONFIRM_DAYS),
                                       delivery_disputed_at__isnull=True).values_list("pk", flat=True))
    done = 0
    for pk in due:
        try:
            with transaction.atomic():
                s = _courier_shipment(pk)
                if s.status == ShipmentStatus.IN_TRANSIT and s.delivery_claimed_at and not s.delivery_disputed_at:
                    _finish_courier(s, "no objection from the customer after 3 days")
                    done += 1
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception("Could not auto-confirm courier shipment %s", pk)
    return done


@transaction.atomic
def courier_mark_delivered(shipment_id, *, by_admin=True):
    """Admin override: finish a courier parcel immediately (for example the customer called support)."""
    s = _courier_shipment(shipment_id)
    if s.status != ShipmentStatus.IN_TRANSIT:
        raise BusinessError("Only a parcel that is in transit with a courier can be marked delivered.")
    return _finish_courier(s, "marked delivered by SmartCart")


# ---------------------------------------------------------------- failed delivery and return to seller

FAIL_REASONS = {
    "customer_unavailable": "The customer was not available",
    "wrong_address": "The address is wrong or could not be found",
    "refused": "The customer refused the parcel",
    "no_cash": "The customer could not pay the cash",
    "unreachable": "The customer's phone could not be reached",
    "other": "Another reason",
}
MAX_DELIVERY_ATTEMPTS = 2            # after this many failed tries the parcel goes back to the seller
RETURN_AFTER_LAST_TRY = timedelta(hours=24)    # a parcel on its last try is returned automatically after this long
RETURN_AFTER_ANY_TRY = timedelta(hours=48)     # and so is any failed parcel nobody has decided about


def _tell_seller(shipment, title, message):
    from shop.models import SellerNotification
    try:
        if shipment.seller_id:
            SellerNotification.objects.create(seller_id=shipment.seller_id, order=shipment.order, title=title, message=message)
    except Exception:  # noqa: BLE001 - a notification must never undo the delivery step
        import logging
        logging.getLogger(__name__).exception("Could not notify the seller about shipment %s", shipment.pk)


@transaction.atomic
def report_failed_attempt(shipment_id, user, reason, note=""):
    """The rider could not hand the parcel over. SmartCart is told and decides: try again, or send it back."""
    shipment = _locked_for_partner(shipment_id, user)
    if shipment.status != ShipmentStatus.OUT_FOR_DELIVERY:
        raise BusinessError("Only a parcel that is out for delivery can be reported as not delivered.")
    reason = str(reason or "")
    if reason not in FAIL_REASONS:
        raise BusinessError("Please choose why the parcel could not be delivered.")
    note = str(note or "").strip()[:200]
    if reason == "other" and len(note) < 5:
        raise BusinessError("Please add a short note about what happened.")
    shipment.delivery_attempts += 1
    shipment.failure_reason, shipment.failure_note, shipment.failed_at = reason, note, timezone.now()
    shipment.status, shipment.eta = ShipmentStatus.FAILED_ATTEMPT, None
    shipment.save(update_fields=["delivery_attempts", "failure_reason", "failure_note", "failed_at", "status", "eta", "updated_at"])
    order = shipment.order
    last = shipment.delivery_attempts >= MAX_DELIVERY_ATTEMPTS
    follow = ("It could not be delivered again, so it will be returned to the seller" + (" and your payment refunded." if order.payment_status == "paid" else "."))\
        if last else "We'll try again soon. Please make sure someone can receive it and your phone is on."
    notify_safely(order.user, "order", "We couldn't deliver your order", f"Order {order.code}: {FAIL_REASONS[reason].lower()}. {follow}", "/orders")
    notify_admins_safely("info", "Delivery failed", f"Order {order.code}: {FAIL_REASONS[reason]} (attempt {shipment.delivery_attempts}). Retry it or return it to the seller.", "/admin/delivery")
    return shipment


@transaction.atomic
def retry_delivery(shipment_id, partner_id=None):
    """Admin: send the parcel out again, with the same rider or another one. Needs a fresh delivery code."""
    s = Shipment.objects.select_for_update().select_related("order", "partner__user").filter(pk=shipment_id).first()
    if s is None:
        raise BusinessError("Shipment not found.")
    if s.status != ShipmentStatus.FAILED_ATTEMPT:
        raise BusinessError("Only a parcel whose delivery attempt failed can be retried.")
    if s.delivery_attempts >= MAX_DELIVERY_ATTEMPTS:
        raise BusinessError(f"This parcel has already been tried {s.delivery_attempts} times. Return it to the seller.")
    partner = DeliveryPartner.objects.select_related("user").filter(pk=partner_id).first() if partner_id else s.partner
    if partner is None or not partner.user.is_active or partner.approval != "approved" or partner.seller_id:
        raise BusinessError("Choose an approved SmartCart delivery partner.")
    if not partner.is_available:
        raise BusinessError(f"{partner.user.name} is off duty right now.")
    s.partner, s.managed_by, s.status = partner, ManagedBy.PLATFORM, ShipmentStatus.ASSIGNED
    s.assigned_at, s.delivery_otp, s.otp_attempts = timezone.now(), new_otp(), 0
    s.save(update_fields=["partner", "managed_by", "status", "assigned_at", "delivery_otp", "otp_attempts", "updated_at"])
    notify_safely(partner.user, "delivery", "Delivery to retry", f"Order {s.order.code} needs another delivery attempt.", "/delivery")
    notify_safely(s.order.user, "order", "We'll deliver again", f"We're trying to deliver order {s.order.code} again. Please be available.", "/orders")
    return s


@transaction.atomic
def start_return(shipment_id, *, reason=""):
    """Send a parcel back to the seller (failed delivery, or a courier returning it)."""
    s = Shipment.objects.select_for_update().select_related("order", "order__user").filter(pk=shipment_id).first()
    if s is None:
        raise BusinessError("Shipment not found.")
    courier_back = s.status == ShipmentStatus.IN_TRANSIT and s.mode == ShipmentMode.COURIER
    if s.status != ShipmentStatus.FAILED_ATTEMPT and not courier_back:
        raise BusinessError("Only a parcel whose delivery failed, or one with a courier, can be sent back.")
    s.status, s.return_started_at = ShipmentStatus.RETURNING, timezone.now()
    if courier_back and not s.failure_reason:
        s.failure_reason, s.failure_note, s.failed_at = "other", (reason or "Returned by the courier")[:200], timezone.now()
    s.save(update_fields=["status", "return_started_at", "failure_reason", "failure_note", "failed_at", "updated_at"])
    order = s.order
    refund_note = " Your payment will be refunded once it is back with the seller." if order.payment_status == "paid" else ""
    notify_safely(order.user, "order", "Your order is going back to the seller", f"Order {order.code} could not be delivered.{refund_note}", "/orders")
    _tell_seller(s, "Parcel coming back", f"Order {order.code} could not be delivered and is on its way back to you. Please confirm when you receive it.")
    return s


@transaction.atomic
def complete_return(shipment_id, *, seller=None):
    """The parcel is back with the seller. The order items are cancelled: stock goes back on sale and a paid order is refunded."""
    from shop.cancellation import cancel_items

    qs = Shipment.objects.select_for_update().select_related("order")
    if seller is not None:
        qs = qs.filter(seller=seller)
    s = qs.filter(pk=shipment_id).first()
    if s is None:
        raise BusinessError("Shipment not found.")
    if s.status != ShipmentStatus.RETURNING:
        raise BusinessError("This parcel is not on its way back.")
    order = Order.objects.select_for_update().get(pk=s.order_id)
    all_items = list(order.items.select_for_update().select_related("product", "seller"))
    mine = set(s.items.values_list("id", flat=True))
    to_cancel = [i for i in all_items if i.id in mine and i.status != "cancelled"]
    refunded = cancel_items(order, all_items, to_cancel, by="system", reason="Could not be delivered") if to_cancel else 0
    from adminpanel.models import PlatformSetting
    s.status, s.returned_at = ShipmentStatus.RETURNED, timezone.now()
    # The rider (or courier) did the trip, so SmartCart still pays for it.
    s.partner_fee = PlatformSetting.load().delivery_partner_fee if s.partner_id and s.managed_by == ManagedBy.PLATFORM else 0
    s.save(update_fields=["status", "returned_at", "partner_fee", "updated_at"])
    msg = f" ₹{refunded} is being refunded to your original payment method." if refunded else ""
    notify_safely(order.user, "order", "Order cancelled", f"Order {order.code} could not be delivered and was cancelled.{msg}", "/orders")
    return s


def escalate_failed_deliveries(now=None):
    """Job: a failed parcel nobody decided about is sent back automatically, so it never sits with a rider forever."""
    now = now or timezone.now()
    due = list(Shipment.objects.filter(status=ShipmentStatus.FAILED_ATTEMPT).filter(
        Q(delivery_attempts__gte=MAX_DELIVERY_ATTEMPTS, failed_at__lte=now - RETURN_AFTER_LAST_TRY) | Q(failed_at__lte=now - RETURN_AFTER_ANY_TRY)
    ).values_list("pk", flat=True))
    sent = 0
    for pk in due:
        try:
            start_return(pk)
            sent += 1
        except BusinessError:
            pass
    return {"returned_automatically": sent}
