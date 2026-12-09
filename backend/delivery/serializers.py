from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote

from django.core.exceptions import ObjectDoesNotExist

from .models import LocationPing, ShipmentMode, ShipmentStatus


def _f(value):
    return float(value) if value is not None else None


def point(lat, lng):
    return {"lat": _f(lat), "lng": _f(lng)} if lat is not None and lng is not None else None


def maps_link(lat, lng, address=""):
    """A Google Maps link for a place: the exact pin when we have one, otherwise a search for the address."""
    if lat is not None and lng is not None:
        return f"https://www.google.com/maps/search/?api=1&query={float(lat)},{float(lng)}"
    return f"https://www.google.com/maps/search/?api=1&query={quote(address)}" if address else ""


def store_name(s):
    try:
        profile = s.seller.seller_profile if s.seller_id else None
    except ObjectDoesNotExist:
        profile = None
    return (profile.store_name if profile and profile.store_name else None) or (s.seller.name if s.seller_id else "") or "Seller"


def pickup_block(s):
    """Where to collect the parcel, in one place: the shop's name, address, pin and a map link."""
    return {
        "name": store_name(s),
        "address": s.pickup_address,
        "point": point(s.pickup_lat, s.pickup_lng),
        "exact": s.pickup_lat is not None and not s.pickup_source,      # the seller pinned it themselves
        "approximate": s.pickup_lat is not None and bool(s.pickup_source),  # we found it from the address
        "map_url": maps_link(s.pickup_lat, s.pickup_lng, s.pickup_address),
    }


def drop_block(s):
    """Where to deliver it: the customer's name, address, pin and a map link."""
    return {
        "name": s.order.shipping_name,
        "address": s.dest_address,
        "point": point(s.dest_lat, s.dest_lng),
        "exact": s.dest_lat is not None and not s.dest_source,
        "approximate": s.dest_lat is not None and bool(s.dest_source),
        "map_url": maps_link(s.dest_lat, s.dest_lng, s.dest_address),
    }


def partner_row(partner, active_count=None):
    row = {
        "id": partner.id,
        "user_id": partner.user_id,
        "name": partner.user.name,
        "email": partner.user.email,
        "phone": partner.phone,
        "vehicle_type": partner.vehicle_type,
        "vehicle_number": partner.vehicle_number,
        "is_available": partner.is_available,
        "is_active": partner.user.is_active,
        "approval": partner.approval,
        "approval_note": partner.approval_note,
        "must_change_password": partner.must_change_password,
        "avatar_url": partner.user.avatar_url,
        "base_lat": _f(partner.base_lat),
        "base_lng": _f(partner.base_lng),
        "base_label": partner.base_label,
        "radius_km": partner.radius_km,
        "area_set": partner.base_lat is not None,
        "own_rider": partner.seller_id is not None,
        "created_at": partner.created_at,
    }
    if active_count is not None:
        row["active_shipments"] = active_count
    return row


def _fail_label(reason):
    from .services import FAIL_REASONS
    return FAIL_REASONS.get(reason, reason)


def shipment_core(s):
    """Fields every audience may see."""
    items = list(s.items.all())
    return {
        "id": s.id,
        "code": s.code,
        "order_id": s.order_id,
        "order_code": s.order.code,
        "status": s.status,
        "items": [{"id": i.id, "name": i.name, "quantity": i.quantity, "status": i.status} for i in items],
        "pickup": point(s.pickup_lat, s.pickup_lng),
        "pickup_address": s.pickup_address,
        "destination": point(s.dest_lat, s.dest_lng),
        "destination_address": s.dest_address,
        "eta": s.eta,
        "location": point(s.last_lat, s.last_lng),
        "last_ping_at": s.last_ping_at,
        "is_demo": s.last_ping_simulated,
        "assigned_at": s.assigned_at,
        "started_at": s.started_at,
        "delivered_at": s.delivered_at,
        "mode": s.mode,
        "managed_by": s.managed_by,
        "ready_for_pickup_at": s.ready_for_pickup_at,
        "accuracy_m": s.last_accuracy_m,
        "delivery_attempts": s.delivery_attempts,
        "failure": ({"reason": s.failure_reason, "label": _fail_label(s.failure_reason), "note": s.failure_note, "at": s.failed_at}
                    if s.failure_reason else None),
        "return_started_at": s.return_started_at,
        "returned_at": s.returned_at,
        "claim": ({"claimed_at": s.delivery_claimed_at, "proof_url": s.delivery_proof_url, "note": s.delivery_claim_note,
                   "auto_confirm_at": s.delivery_claimed_at + timedelta(days=3), "disputed_at": s.delivery_disputed_at,
                   "dispute_reason": s.dispute_reason} if s.delivery_claimed_at else None),
        "distance_km": _f(s.distance_km),
        "location_source": {"pickup": s.pickup_source, "destination": s.dest_source},
        "courier": ({"name": s.courier_name, "tracking_number": s.tracking_number, "tracking_url": s.tracking_url,
                     "expected_delivery": s.expected_delivery, "shipped_at": s.courier_shipped_at} if s.mode == ShipmentMode.COURIER and s.courier_name else None),
    }


def customer_payload(s, trail_limit=60):
    """What the customer sees. The OTP is revealed only while the parcel is out for delivery."""
    out = shipment_core(s)
    partner = s.partner
    out["partner"] = (
        {"name": partner.user.name, "phone": partner.phone, "vehicle": partner.get_vehicle_type_display(),
         "vehicle_number": partner.vehicle_number}
        if partner else None
    )
    out["delivery_otp"] = s.delivery_otp if s.status == ShipmentStatus.OUT_FOR_DELIVERY else None
    pings = list(LocationPing.objects.filter(shipment=s).order_by("-created_at")[:trail_limit])
    out["trail"] = [point(p.lat, p.lng) for p in reversed(pings)]
    return out


def partner_payload(s):
    out = shipment_core(s)
    order = s.order
    out["customer"] = {"name": order.shipping_name, "phone": order.phone, "instructions": order.delivery_instructions}
    out["pickup_details"] = pickup_block(s)
    out["drop_details"] = drop_block(s)
    out["payment"] = {
        "method": order.payment_method,
        # Cash the partner must collect at the door: this parcel's share of the order, not necessarily the whole order.
        "collect_cash": _cash_to_collect(s),
        "cash_to_return": str(s.cod_amount) if s.status == ShipmentStatus.DELIVERED and s.cod_amount > 0 and not s.cod_remitted_at else None,
    }
    out["otp_attempts"] = s.otp_attempts
    return out


def _cash_to_collect(s):
    order = s.order
    if order.payment_method != "cod" or order.payment_status != "cod_pending" or s.status not in (ShipmentStatus.ASSIGNED, ShipmentStatus.OUT_FOR_DELIVERY):
        return None
    from .services import cod_due  # imported here: services imports this module's siblings
    amount = cod_due(s)
    return str(amount) if amount > 0 else None


def staff_payload(s):
    """Seller and admin view: assignment details, no OTP."""
    out = shipment_core(s)
    out["partner"] = (
        {"id": s.partner_id, "name": s.partner.user.name, "phone": s.partner.phone} if s.partner else None
    )
    out["seller_name"] = s.seller.name if s.seller else None
    out["store_name"] = store_name(s)
    out["otp_attempts"] = s.otp_attempts
    out["customer_name"] = s.order.shipping_name
    out["pickup_details"] = pickup_block(s)
    out["drop_details"] = drop_block(s)
    out["payment_method"] = s.order.payment_method
    out["cod"] = ({"amount": float(s.cod_amount), "remitted_at": s.cod_remitted_at, "reference": s.cod_remit_ref,
                   "held_by": "courier" if s.mode == ShipmentMode.COURIER else "rider"} if s.cod_amount and s.cod_amount > 0 else None)
    out["courier_payment"] = ({"cost": float(s.courier_cost), "paid_at": s.courier_paid_at, "reference": s.courier_payment_ref}
                              if s.mode == ShipmentMode.COURIER and s.courier_name else None)
    out["partner_fee"] = float(s.partner_fee)
    out["seller_fee"] = float(s.seller_fee)
    out["eligible_partners"] = []
    out["needs_courier"] = False
    if s.status in (ShipmentStatus.AWAITING_PARTNER, ShipmentStatus.ASSIGNED):
        if s.mode == ShipmentMode.COURIER:
            out["needs_courier"] = True
        else:
            from .services import eligible_partners  # imported here: services imports this module's siblings
            found = [{**partner_row(p, p.active_count), "distance_km": round(km, 1) if km is not None else None} for p, km in eligible_partners(s)]
            out["eligible_partners"] = found
            # Nobody on duty within range: SmartCart should book a courier instead.
            out["needs_courier"] = not found and s.status == ShipmentStatus.AWAITING_PARTNER
    return out


def seller_payload(s):
    """What a seller sees: progress of their parcel. Never SmartCart's costs, cash or rider list."""
    out = shipment_core(s)
    out["partner"] = {"name": s.partner.user.name, "phone": s.partner.phone} if s.partner else None
    out["customer_name"] = s.order.shipping_name
    out["pickup_details"] = pickup_block(s)
    return out
