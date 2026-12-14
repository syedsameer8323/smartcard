"""Reverse logistics: collecting an approved return from the customer and bringing it back to the seller.

approved return -> pickup created (awaiting_partner)
  local:   admin (or auto-assign) gives it to a rider        -> assigned
           rider hands in the customer's pickup code          -> in_transit
           rider drops it at the seller                       -> delivered
  courier: admin books a courier (name, tracking, cost)       -> in_transit
           admin records that the courier delivered it        -> delivered
  failed:  customer not there -> failed_attempt -> admin retries (new code) or closes the pickup

The seller then confirms receipt on the return itself (returns.apply_action "received"), which is what releases the
refund or replacement. Nothing here moves money: the refund still waits for the seller's confirmation.
"""
import logging
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, F, Q
from django.utils import timezone

from shop.models import SellerNotification
from shop.notifications import notify_admins_safely, notify_safely
from shop.serializers import BusinessError
from users.models import SellerProfile

from .geo import haversine_km
from .geocode import geocode_address
from .models import (ACTIVE_PICKUP_STATUSES, DeliveryPartner, ManagedBy, PickupStatus, ReturnPickup, ShipmentMode)
from .services import GEO_RETRY, OTP_MAX_ATTEMPTS, _clean_cost, _clean_courier, new_otp

logger = logging.getLogger(__name__)

MAX_PICKUP_ATTEMPTS = 2                      # after this many failed tries an admin must retry or close it
CLOSE_AFTER_LAST_TRY = timedelta(hours=48)   # a pickup nobody decided about is closed automatically after this long
FAIL_REASONS = {
    "customer_unavailable": "The customer was not available",
    "wrong_address": "The address is wrong or could not be found",
    "item_not_ready": "The item was not packed or ready",
    "refused_handover": "The customer would not hand the item over",
    "unreachable": "The customer's phone could not be reached",
    "other": "Another reason",
}
# What a rider may do, grouped for the partner app.
RIDER_ACTIVE = (PickupStatus.ASSIGNED, PickupStatus.IN_TRANSIT)


def _address_line(order):
    parts = [order.house_building, order.street, order.locality, order.city, order.state, order.postal_code]
    return ", ".join(p for p in parts if p) or order.address


def _item_name(pickup):
    return pickup.return_request.order_item.name


def _tell_seller(pickup, title, message):
    try:
        if pickup.seller_id:
            SellerNotification.objects.create(seller_id=pickup.seller_id, order=pickup.return_request.order_item.order, title=title, message=message)
    except Exception:  # noqa: BLE001 - a notification must never undo the step
        logger.exception("Could not notify the seller about pickup %s", pickup.pk)


# ------------------------------------------------------------------ creating and preparing


def create_pickup(rr):
    """Called when a return is approved. Safe to call twice. Never raises into the approval."""
    existing = ReturnPickup.objects.filter(return_request=rr).first()
    if existing:
        return existing
    item = rr.order_item
    order = item.order
    profile = SellerProfile.objects.filter(user_id=item.seller_id).first() if item.seller_id else None
    pickup = ReturnPickup.objects.create(
        return_request=rr, seller_id=item.seller_id, pickup_code=new_otp(),
        customer_name=order.shipping_name, customer_phone=order.phone, customer_address=_address_line(order),
        customer_lat=order.latitude, customer_lng=order.longitude,
        seller_address=getattr(profile, "pickup_address", "") or "",
        seller_lat=getattr(profile, "pickup_lat", None), seller_lng=getattr(profile, "pickup_lng", None))
    transaction.on_commit(lambda pk=pickup.pk: pickup_ready(pk))
    return pickup


def pickup_ready(pickup_id):
    """Work out the distance, tell the admins, and (if switched on) give it to the nearest rider. Never raises."""
    try:
        p = prepare_pickup(pickup_id)
        if p is None:
            return None
        km = f" ({p.distance_km} km)" if p.distance_km is not None else ""
        notify_admins_safely("info", "Return pickup to arrange",
                             f"{_item_name(p)} ({p.return_request.order_item.order.code}) must be collected from the customer{km}. Assign a rider or book a courier.", "/admin/return-pickups")
        notify_safely(p.return_request.user, "return", "Pickup being arranged",
                      f"We'll collect {_item_name(p)} from you. Keep it packed and have your pickup code ready (see Returns).", "/returns")
        from adminpanel.models import PlatformSetting
        if PlatformSetting.load().auto_assign_partners:
            _, outcome = auto_assign_pickup(p.pk)
            if outcome in ("no_partner", "courier"):
                why = "is too far for a local rider" if outcome == "courier" else "has no free rider within range"
                notify_admins_safely("info", "Book a courier for a return", f"The return pickup for {p.return_request.order_item.order.code} {why}.", "/admin/return-pickups")
        return p
    except Exception:  # noqa: BLE001
        logger.exception("pickup_ready failed for %s", pickup_id)
        return None


def prepare_pickup(pickup_id, *, force=False):
    """Fill in missing map pins from the addresses, work out the distance, and switch far-away pickups to a courier."""
    try:
        p = ReturnPickup.objects.select_related("return_request__order_item__order").filter(pk=pickup_id).first()
        if p is None:
            return None
        now = timezone.now()
        changed = []
        order = p.return_request.order_item.order
        if (p.customer_lat is None or p.seller_lat is None) and (force or p.geo_tried_at is None or now - p.geo_tried_at > GEO_RETRY):
            p.geo_tried_at = now
            changed.append("geo_tried_at")
            if p.customer_lat is None and p.customer_address:
                found = geocode_address(p.customer_address, order.postal_code)
                if found:
                    p.customer_lat, p.customer_lng, p.customer_source = found[0], found[1], "geocoded"
                    changed += ["customer_lat", "customer_lng", "customer_source"]
            if p.seller_lat is None and p.seller_address:
                found = geocode_address(p.seller_address, "")
                if found:
                    p.seller_lat, p.seller_lng, p.seller_source = found[0], found[1], "geocoded"
                    changed += ["seller_lat", "seller_lng", "seller_source"]
        if None not in (p.customer_lat, p.seller_lat):
            km = Decimal(str(haversine_km(float(p.customer_lat), float(p.customer_lng), float(p.seller_lat), float(p.seller_lng)))).quantize(Decimal("0.1"))
            if km != p.distance_km:
                p.distance_km = km
                changed.append("distance_km")
            from adminpanel.models import PlatformSetting
            if p.mode == ShipmentMode.LOCAL and p.status in (PickupStatus.AWAITING_PARTNER, PickupStatus.ASSIGNED) and km > PlatformSetting.load().local_delivery_km:
                p.mode = ShipmentMode.COURIER
                changed.append("mode")
                if p.partner_id:
                    p.partner, p.assigned_at, p.status = None, None, PickupStatus.AWAITING_PARTNER
                    changed += ["partner", "assigned_at", "status"]
        if changed:
            p.save(update_fields=changed + ["updated_at"])
        return p
    except Exception:  # noqa: BLE001 - map look-ups are a convenience, never a reason to fail
        logger.exception("prepare_pickup failed for %s", pickup_id)
        return None


def location_problems(p):
    problems = []
    if p.customer_lat is None and not p.customer_address:
        problems.append("the customer's address is missing")
    if p.seller_lat is None and not p.seller_address:
        problems.append("the seller has not set a pickup location")
    return problems


# ------------------------------------------------------------------ assigning riders


def _rider_km(partner, p):
    """The rider goes to the CUSTOMER first, so their working area is measured to the customer's address."""
    if None in (partner.base_lat, partner.base_lng, p.customer_lat, p.customer_lng):
        return None
    return haversine_km(float(partner.base_lat), float(partner.base_lng), float(p.customer_lat), float(p.customer_lng))


def eligible_riders(p):
    """[(partner, km)] on duty, approved and working near the customer, nearest first. Empty for courier pickups."""
    if p.mode == ShipmentMode.COURIER:
        return []
    from .models import ACTIVE_STATUSES
    partners = (DeliveryPartner.objects.select_related("user")
                .filter(seller__isnull=True, user__is_active=True, is_available=True, approval="approved")
                .annotate(active_count=Count("shipments", filter=Q(shipments__status__in=ACTIVE_STATUSES), distinct=True)
                          + Count("return_pickups", filter=Q(return_pickups__status__in=RIDER_ACTIVE), distinct=True)))
    out = []
    for partner in partners:
        km = _rider_km(partner, p)
        if p.customer_lat is None or (km is not None and km <= partner.radius_km):
            out.append((partner, km))
    out.sort(key=lambda pair: (pair[1] is None, pair[1] or 0, pair[0].active_count))
    return out


@transaction.atomic
def assign_pickup(pickup_id, partner_id, *, override=False):
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id).first()
    if p is None:
        raise BusinessError("Pickup not found.")
    if p.status not in (PickupStatus.AWAITING_PARTNER, PickupStatus.ASSIGNED):
        raise BusinessError("This pickup has already started, so it can't be reassigned.")
    prepare_pickup(p.pk)
    p.refresh_from_db()
    if p.mode == ShipmentMode.COURIER:
        raise BusinessError(f"This pickup is about {p.distance_km or '?'} km long, too far for a local rider. Book a courier instead.")
    problems = location_problems(p)
    if problems:
        raise BusinessError("A rider can't be sent yet: " + " and ".join(problems) + ".")
    partner = DeliveryPartner.objects.select_related("user").filter(pk=partner_id).first()
    if partner is None or not partner.user.is_active:
        raise BusinessError("Choose an active delivery partner.")
    if partner.seller_id:
        raise BusinessError(f"{partner.user.name} is a seller's private rider. SmartCart assigns its own riders only.")
    if partner.approval != "approved":
        raise BusinessError(f"{partner.user.name} has not been approved as a delivery partner yet.")
    if not partner.is_available:
        raise BusinessError(f"{partner.user.name} is off duty right now.")
    if not override and p.customer_lat is not None:
        if partner.base_lat is None:
            raise BusinessError(f"{partner.user.name} has not set a working area yet, so we can't tell if the customer is nearby.")
        km = _rider_km(partner, p)
        if km is not None and km > partner.radius_km:
            raise BusinessError(f"{partner.user.name} works within {partner.radius_km} km of {partner.base_label or 'their base'}, but the customer is {km:.0f} km away.")
    p.partner, p.managed_by, p.status, p.assigned_at = partner, ManagedBy.PLATFORM, PickupStatus.ASSIGNED, timezone.now()
    p.save(update_fields=["partner", "managed_by", "status", "assigned_at", "updated_at"])
    notify_safely(partner.user, "delivery", "Return pickup assigned", f"Collect a return from {p.customer_name} and take it to the seller.", "/delivery")
    notify_safely(p.return_request.user, "return", "A rider will collect your return",
                  f"{partner.user.name} will collect {_item_name(p)} from you. Have your pickup code ready.", "/returns")
    return p


def auto_assign_pickup(pickup_id):
    """Returns (pickup, outcome): assigned | courier | no_partner | manual | skipped."""
    p = prepare_pickup(pickup_id)
    if p is None or p.status != PickupStatus.AWAITING_PARTNER:
        return p, "skipped"
    if p.mode == ShipmentMode.COURIER:
        return p, "courier"
    if p.customer_lat is None:
        return p, "manual"
    riders = eligible_riders(p)
    if not riders:
        return p, "no_partner"
    try:
        return assign_pickup(p.pk, riders[0][0].pk), "assigned"
    except BusinessError:
        return p, "manual"


# ------------------------------------------------------------------ couriers


@transaction.atomic
def book_courier_pickup(pickup_id, *, courier_name="", tracking_number="", tracking_url="", courier_cost=None):
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id).first()
    if p is None:
        raise BusinessError("Pickup not found.")
    if p.status not in (PickupStatus.AWAITING_PARTNER, PickupStatus.ASSIGNED):
        raise BusinessError("This pickup has already started, so it can't be switched to a courier.")
    p.courier_name, p.tracking_number, p.tracking_url, _ = _clean_courier(courier_name, tracking_number, tracking_url, None)
    p.courier_cost = _clean_cost(courier_cost)
    p.mode, p.status, p.partner, p.assigned_at, p.managed_by = ShipmentMode.COURIER, PickupStatus.IN_TRANSIT, None, None, ManagedBy.COURIER
    p.picked_up_at = timezone.now()
    p.save()
    notify_safely(p.return_request.user, "return", "A courier will collect your return",
                  f"{p.courier_name}, tracking number {p.tracking_number}, will collect {_item_name(p)}.", "/returns")
    _tell_seller(p, "Return on its way", f"{_item_name(p)} is coming back by courier ({p.courier_name}, {p.tracking_number}).")
    return p


@transaction.atomic
def courier_delivered_pickup(pickup_id):
    """Admin: the courier delivered the returned item to the seller."""
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id).first()
    if p is None:
        raise BusinessError("Pickup not found.")
    if p.status != PickupStatus.IN_TRANSIT or p.mode != ShipmentMode.COURIER:
        raise BusinessError("Only a pickup that is with a courier can be marked as reached the seller.")
    return _arrived(p)


@transaction.atomic
def record_pickup_courier_payment(pickup_id, *, amount=None, reference=""):
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id).first()
    if p is None or p.mode != ShipmentMode.COURIER or not p.courier_name:
        raise BusinessError("This pickup is not with a courier.")
    if p.courier_paid_at:
        raise BusinessError("The courier has already been paid for this pickup.")
    if amount not in (None, ""):
        p.courier_cost = _clean_cost(amount)
    if p.courier_cost <= 0:
        raise BusinessError("Enter what the courier charged before marking it paid.")
    p.courier_paid_at, p.courier_payment_ref = timezone.now(), str(reference or "").strip()[:120]
    p.save(update_fields=["courier_cost", "courier_paid_at", "courier_payment_ref", "updated_at"])
    return p


# ------------------------------------------------------------------ the rider's steps


def _locked_for_rider(pickup_id, user):
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id, partner__user=user).first()
    if p is None:
        raise BusinessError("Pickup not found.")
    return p


class _WrongCode(Exception):
    pass


@transaction.atomic
def _collect(pickup_id, user, code):
    p = _locked_for_rider(pickup_id, user)
    if p.status != PickupStatus.ASSIGNED:
        raise BusinessError("This pickup is not waiting to be collected.")
    if p.code_attempts >= OTP_MAX_ATTEMPTS:
        raise BusinessError("Too many wrong codes. Contact SmartCart support to reset the pickup code.")
    if not secrets.compare_digest(str(code or "").strip(), p.pickup_code):
        raise _WrongCode()
    p.status, p.picked_up_at = PickupStatus.IN_TRANSIT, timezone.now()
    p.save(update_fields=["status", "picked_up_at", "updated_at"])
    notify_safely(p.return_request.user, "return", "Your return was collected", f"{_item_name(p)} is on its way back to the seller.", "/returns")
    _tell_seller(p, "Return on its way", f"{_item_name(p)} was collected from the customer and is coming to you. Check it and confirm when it arrives.")
    return p


def collect_item(pickup_id, user, code):
    """The rider is with the customer: the customer's code proves the item was handed over."""
    try:
        return _collect(pickup_id, user, code)
    except _WrongCode:
        ReturnPickup.objects.filter(pk=pickup_id).update(code_attempts=F("code_attempts") + 1)
        used = ReturnPickup.objects.values_list("code_attempts", flat=True).get(pk=pickup_id)
        left = OTP_MAX_ATTEMPTS - used
        raise BusinessError("That code is not correct." + (f" {left} attempt(s) left." if left > 0 else " The code is now locked."))


def _arrived(p):
    from adminpanel.models import PlatformSetting
    p.status, p.delivered_at = PickupStatus.DELIVERED, timezone.now()
    p.partner_fee = PlatformSetting.load().delivery_partner_fee if p.partner_id and p.managed_by == ManagedBy.PLATFORM else 0
    p.save(update_fields=["status", "delivered_at", "partner_fee", "updated_at"])
    _tell_seller(p, "Returned item arrived", f"{_item_name(p)} has reached you. Please check it and confirm 'Item received' on the return.")
    notify_safely(p.return_request.user, "return", "Your return reached the seller", f"The seller has {_item_name(p)} and is checking it. We'll update you.", "/returns")
    if p.seller_id:
        notify_safely(p.seller, "return", "Returned item arrived", f"{_item_name(p)} has reached you. Confirm 'Item received' on the return.", "/seller/returns")
    return p


@transaction.atomic
def hand_to_seller(pickup_id, user):
    p = _locked_for_rider(pickup_id, user)
    if p.status != PickupStatus.IN_TRANSIT or p.mode != ShipmentMode.LOCAL:
        raise BusinessError("Collect the item from the customer first.")
    return _arrived(p)


@transaction.atomic
def report_failed_pickup(pickup_id, user, reason, note=""):
    p = _locked_for_rider(pickup_id, user)
    if p.status != PickupStatus.ASSIGNED:
        raise BusinessError("Only a pickup that is waiting to be collected can be reported as failed.")
    reason = str(reason or "")
    if reason not in FAIL_REASONS:
        raise BusinessError("Please choose why the item could not be collected.")
    note = str(note or "").strip()[:200]
    if reason == "other" and len(note) < 5:
        raise BusinessError("Please add a short note about what happened.")
    p.attempts += 1
    p.failure_reason, p.failure_note, p.failed_at, p.status = reason, note, timezone.now(), PickupStatus.FAILED_ATTEMPT
    p.save(update_fields=["attempts", "failure_reason", "failure_note", "failed_at", "status", "updated_at"])
    last = p.attempts >= MAX_PICKUP_ATTEMPTS
    follow = "This was the last try, so your return may be closed unless you contact support." if last else "We'll try again soon. Please keep the item packed and your phone on."
    notify_safely(p.return_request.user, "return", "We couldn't collect your return", f"{FAIL_REASONS[reason]}. {follow}", "/returns")
    notify_admins_safely("info", "Return pickup failed", f"{p.return_request.order_item.order.code}: {FAIL_REASONS[reason]} (attempt {p.attempts}). Retry it or close it.", "/admin/return-pickups")
    return p


# ------------------------------------------------------------------ admin decisions


@transaction.atomic
def retry_pickup(pickup_id, partner_id=None):
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id).first()
    if p is None:
        raise BusinessError("Pickup not found.")
    if p.status != PickupStatus.FAILED_ATTEMPT:
        raise BusinessError("Only a pickup whose attempt failed can be retried.")
    if p.attempts >= MAX_PICKUP_ATTEMPTS:
        raise BusinessError(f"This pickup has already been tried {p.attempts} times. Close it instead.")
    partner = DeliveryPartner.objects.select_related("user").filter(pk=partner_id).first() if partner_id else p.partner
    if partner is None or not partner.user.is_active or partner.approval != "approved" or partner.seller_id:
        raise BusinessError("Choose an approved SmartCart delivery partner.")
    if not partner.is_available:
        raise BusinessError(f"{partner.user.name} is off duty right now.")
    p.partner, p.managed_by, p.status = partner, ManagedBy.PLATFORM, PickupStatus.ASSIGNED
    p.assigned_at, p.pickup_code, p.code_attempts = timezone.now(), new_otp(), 0
    p.save(update_fields=["partner", "managed_by", "status", "assigned_at", "pickup_code", "code_attempts", "updated_at"])
    notify_safely(partner.user, "delivery", "Return pickup to retry", f"Another attempt to collect a return from {p.customer_name}.", "/delivery")
    notify_safely(p.return_request.user, "return", "We'll try to collect again", "Please keep the item packed and be available. Your pickup code has changed: see Returns.", "/returns")
    return p


@transaction.atomic
def reset_pickup_code(pickup_id):
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id).first()
    if p is None:
        raise BusinessError("Pickup not found.")
    if p.status not in ACTIVE_PICKUP_STATUSES:
        raise BusinessError("This pickup is already closed.")
    p.pickup_code, p.code_attempts = new_otp(), 0
    p.save(update_fields=["pickup_code", "code_attempts", "updated_at"])
    return p


@transaction.atomic
def cancel_pickup(pickup_id, *, close_return, note=""):
    """Stop a pickup.

    close_return=False: the pickup is not needed any more (the customer returned the item another way); the return stays
    approved so the seller can confirm receipt. close_return=True: the item could not be collected, so the return is
    cancelled and nothing is refunded.
    """
    p = ReturnPickup.objects.select_for_update().filter(pk=pickup_id).first()
    if p is None:
        raise BusinessError("Pickup not found.")
    if p.status not in ACTIVE_PICKUP_STATUSES:
        raise BusinessError("This pickup is already closed.")
    note = str(note or "").strip()[:300]
    p.status, p.cancel_note = PickupStatus.CANCELLED, note
    p.save(update_fields=["status", "cancel_note", "updated_at"])
    rr = p.return_request
    if close_return and rr.status == "approved":
        rr.status = "cancelled"
        rr.seller_note = (note or "The item could not be collected from you.")[:500]
        rr.save(update_fields=["status", "seller_note", "updated_at"])
        notify_safely(rr.user, "return", "Your return was closed", f"We couldn't collect {_item_name(p)}, so the return was closed. Contact support if you still need help.", "/returns")
        _tell_seller(p, "Return closed", f"The return of {_item_name(p)} was closed because it could not be collected.")
    return p


def close_stale_failed_pickups(now=None):
    """Job: a pickup that failed its last try and that nobody decided about is closed, so a return never hangs forever."""
    now = now or timezone.now()
    due = list(ReturnPickup.objects.filter(status=PickupStatus.FAILED_ATTEMPT, attempts__gte=MAX_PICKUP_ATTEMPTS,
                                           failed_at__lte=now - CLOSE_AFTER_LAST_TRY).values_list("pk", flat=True))
    closed = 0
    for pk in due:
        try:
            cancel_pickup(pk, close_return=True, note="The item could not be collected after several tries.")
            closed += 1
        except BusinessError:
            pass
    return {"closed": closed}


def blocks_receipt(rr):
    """Why the seller cannot confirm receipt yet, or None. The item must have reached the seller first."""
    p = ReturnPickup.objects.filter(return_request=rr).first()
    if p is None or p.status in (PickupStatus.DELIVERED, PickupStatus.CANCELLED):
        return None
    return "The item hasn't reached you yet. Confirm it once the rider or courier delivers it."


def pickup_summary(rr, *, with_code=False):
    """What the return screens show about the pickup, or None when the return has none."""
    try:
        p = rr.pickup
    except ReturnPickup.DoesNotExist:
        return None
    out = {"id": p.id, "code": p.code, "status": p.status, "status_label": p.get_status_display(), "mode": p.mode,
           "rider": p.partner.user.name if p.partner_id and p.mode == ShipmentMode.LOCAL else "",
           "courier_name": p.courier_name, "tracking_number": p.tracking_number, "tracking_url": p.tracking_url,
           "attempts": p.attempts, "failure": FAIL_REASONS.get(p.failure_reason, "") if p.status == PickupStatus.FAILED_ATTEMPT else "",
           "picked_up_at": p.picked_up_at, "delivered_at": p.delivered_at, "address": p.customer_address}
    if with_code and p.status in (PickupStatus.ASSIGNED, PickupStatus.FAILED_ATTEMPT, PickupStatus.AWAITING_PARTNER):
        out["pickup_code"] = p.pickup_code
    return out
