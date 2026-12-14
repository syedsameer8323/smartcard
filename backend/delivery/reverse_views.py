"""Return pickups (reverse logistics): the rider's screens and the admin's controls."""
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from adminpanel.permissions import IsAnyAdmin, IsSuperAdmin
from adminpanel.views import AdminPagination
from shop.serializers import BusinessError
from users.audit import log_action

from . import reverse
from .models import ACTIVE_PICKUP_STATUSES, PickupStatus, ReturnPickup
from .permissions import IsApprovedPartner
from .serializers import maps_link, point


def pickup_qs():
    return ReturnPickup.objects.select_related("return_request__order_item__order", "return_request__user", "seller", "seller__seller_profile", "partner__user")


def _store(p):
    try:
        prof = p.seller.seller_profile if p.seller_id else None
    except Exception:  # noqa: BLE001
        prof = None
    return (prof.store_name if prof and prof.store_name else None) or (p.seller.name if p.seller_id else "") or "Seller"


def pickup_row(p, *, rider=False):
    """One pickup for the rider app (rider=True: includes the customer's phone) or the admin list."""
    rr = p.return_request
    item = rr.order_item
    row = {
        "id": p.id, "code": p.code, "kind": "pickup", "status": p.status, "status_label": p.get_status_display(), "mode": p.mode,
        "return_id": rr.id, "return_kind": rr.kind, "reason": rr.get_reason_display(),
        "order_id": item.order_id, "order_code": item.order.code, "item": {"name": item.name, "quantity": item.quantity, "image_url": item.image_url},
        "customer": {"name": p.customer_name, "phone": p.customer_phone, "address": p.customer_address, "point": point(p.customer_lat, p.customer_lng),
                     "approximate": p.customer_lat is not None and bool(p.customer_source), "map_url": maps_link(p.customer_lat, p.customer_lng, p.customer_address)},
        "seller": {"name": _store(p), "address": p.seller_address, "point": point(p.seller_lat, p.seller_lng),
                   "approximate": p.seller_lat is not None and bool(p.seller_source), "map_url": maps_link(p.seller_lat, p.seller_lng, p.seller_address)},
        "distance_km": float(p.distance_km) if p.distance_km is not None else None,
        "attempts": p.attempts, "failure": ({"reason": p.failure_reason, "label": reverse.FAIL_REASONS.get(p.failure_reason, p.failure_reason), "note": p.failure_note, "at": p.failed_at}
                                            if p.failure_reason else None),
        "assigned_at": p.assigned_at, "picked_up_at": p.picked_up_at, "delivered_at": p.delivered_at, "created_at": p.created_at,
        "partner_fee": float(p.partner_fee),
    }
    if not rider:
        row.update({"partner": {"id": p.partner_id, "name": p.partner.user.name} if p.partner_id else None,
                    "courier": {"name": p.courier_name, "tracking_number": p.tracking_number, "tracking_url": p.tracking_url, "cost": float(p.courier_cost), "paid_at": p.courier_paid_at, "payment_ref": p.courier_payment_ref}
                    if p.courier_name else None,
                    "locations_missing": reverse.location_problems(p), "cancel_note": p.cancel_note, "return_status": rr.status})
    return row


# ---------------------------------------------------------------- rider


class PartnerPickupListView(APIView):
    permission_classes = [IsApprovedPartner]

    def get(self, request):
        qs = pickup_qs().filter(partner__user=request.user)
        active = qs.filter(status__in=(PickupStatus.ASSIGNED, PickupStatus.IN_TRANSIT, PickupStatus.FAILED_ATTEMPT))
        done = qs.filter(status=PickupStatus.DELIVERED).order_by("-delivered_at")[:15]
        return Response({"active": [pickup_row(p, rider=True) for p in active], "recent": [pickup_row(p, rider=True) for p in done]})


class _RiderAction(APIView):
    permission_classes = [IsApprovedPartner]

    def respond(self, request, pk, p):
        return Response(pickup_row(pickup_qs().get(pk=p.pk), rider=True))


class PartnerPickupCollectView(_RiderAction):
    def post(self, request, pk):
        p = reverse.collect_item(pk, request.user, request.data.get("code"))
        return self.respond(request, pk, p)


class PartnerPickupDeliverView(_RiderAction):
    def post(self, request, pk):
        return self.respond(request, pk, reverse.hand_to_seller(pk, request.user))


class PartnerPickupFailedView(_RiderAction):
    def post(self, request, pk):
        p = reverse.report_failed_pickup(pk, request.user, request.data.get("reason"), request.data.get("note", ""))
        return self.respond(request, pk, p)


# ---------------------------------------------------------------- admin


class AdminPickupListView(APIView):
    """GET ?status=active|failed|done|all&page= ; every row also lists the riders that could take it."""

    permission_classes = [IsAnyAdmin]

    def get(self, request):
        qs = pickup_qs()
        status = request.query_params.get("status", "active")
        if status == "active":
            qs = qs.filter(status__in=ACTIVE_PICKUP_STATUSES)
        elif status in PickupStatus.values:
            qs = qs.filter(status=status)
        elif status == "done":
            qs = qs.filter(status__in=(PickupStatus.DELIVERED, PickupStatus.CANCELLED))
        counts = {r["status"]: r["n"] for r in ReturnPickup.objects.values("status").annotate(n=__import__("django.db.models", fromlist=["Count"]).Count("id"))}
        page = AdminPagination()
        rows = page.paginate_queryset(qs, request)
        out = []
        for p in rows:
            row = pickup_row(p)
            if p.status in (PickupStatus.AWAITING_PARTNER, PickupStatus.ASSIGNED, PickupStatus.FAILED_ATTEMPT) and p.mode == "local":
                row["eligible"] = [{"id": d.id, "name": d.user.name, "km": round(km, 1) if km is not None else None, "active": d.active_count} for d, km in reverse.eligible_riders(p)[:10]]
            out.append(row)
        resp = page.get_paginated_response(out)
        resp.data["counts"] = counts
        return resp


class _AdminPickupAction(APIView):
    permission_classes = [IsSuperAdmin]
    event = ""

    def run(self, request, pk):
        raise NotImplementedError

    def post(self, request, pk):
        p = self.run(request, pk)
        log_action(request, f"pickup.{self.event}", p.return_request, pickup=p.pk, order=p.return_request.order_item.order.code)
        return Response(pickup_row(pickup_qs().get(pk=p.pk)))


class AdminPickupAssignView(_AdminPickupAction):
    event = "assign"

    def run(self, request, pk):
        if not request.data.get("partner_id"):
            raise BusinessError("Choose a delivery partner.")
        return reverse.assign_pickup(pk, request.data.get("partner_id"), override=bool(request.data.get("override")))


class AdminPickupAutoAssignView(_AdminPickupAction):
    event = "auto_assign"

    def run(self, request, pk):
        p, outcome = reverse.auto_assign_pickup(pk)
        if outcome == "no_partner":
            raise BusinessError("No on-duty rider is working near the customer. Book a courier or assign one by hand.")
        if outcome == "courier":
            raise BusinessError("This pickup is too far for a local rider. Book a courier.")
        if outcome == "manual":
            raise BusinessError("The customer's location is unknown, so pick a rider by hand.")
        if p is None:
            raise BusinessError("Pickup not found.")
        return p


class AdminPickupCourierView(_AdminPickupAction):
    event = "courier"

    def run(self, request, pk):
        d = request.data
        return reverse.book_courier_pickup(pk, courier_name=d.get("courier_name"), tracking_number=d.get("tracking_number"), tracking_url=d.get("tracking_url"), courier_cost=d.get("courier_cost"))


class AdminPickupCourierDeliveredView(_AdminPickupAction):
    event = "courier_delivered"

    def run(self, request, pk):
        return reverse.courier_delivered_pickup(pk)


class AdminPickupCourierPaymentView(_AdminPickupAction):
    event = "courier_payment"

    def run(self, request, pk):
        return reverse.record_pickup_courier_payment(pk, amount=request.data.get("amount"), reference=request.data.get("reference", ""))


class AdminPickupRetryView(_AdminPickupAction):
    event = "retry"

    def run(self, request, pk):
        return reverse.retry_pickup(pk, request.data.get("partner_id"))


class AdminPickupResetCodeView(_AdminPickupAction):
    event = "reset_code"

    def run(self, request, pk):
        return reverse.reset_pickup_code(pk)


class AdminPickupCancelView(_AdminPickupAction):
    """close_return=true: the item could not be collected, the return is closed. false: no pickup needed, the return carries on."""

    event = "cancel"

    def run(self, request, pk):
        return reverse.cancel_pickup(pk, close_return=bool(request.data.get("close_return")), note=request.data.get("note", ""))
