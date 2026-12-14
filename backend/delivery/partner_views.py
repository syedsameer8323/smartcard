"""Delivery partner app: apply, route, earnings and history."""
from datetime import timedelta
from decimal import Decimal

from urllib.parse import quote

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from shop.models import Order
from shop.notifications import notify_admins_safely
from shop.serializers import BusinessError
from users.activity import record_activity
from users.models import Role, User, UserActivity

from . import routing, services
from .models import DeliveryPartner, PartnerApproval, PartnerPayout, Shipment, ShipmentStatus, VehicleType
from .permissions import IsApprovedPartner
from .serializers import shipment_core
from .views import PHONE_RE

PAGE_SIZE = 12


class PartnerApplyView(APIView):
    """Public "become a delivery partner" form. The account exists straight away but cannot take deliveries until an admin approves it."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    @transaction.atomic
    def post(self, request):
        d = request.data
        name, email = str(d.get("name", "")).strip(), str(d.get("email", "")).strip().lower()
        phone, password = str(d.get("phone", "")).strip(), str(d.get("password", ""))
        vehicle = d.get("vehicle_type", VehicleType.BIKE)
        if not (2 <= len(name) <= 150):
            raise BusinessError("Enter your full name.")
        try:
            validate_email(email)
        except DjangoValidationError:
            raise BusinessError("Enter a valid email address.")
        if not PHONE_RE.fullmatch(phone):
            raise BusinessError("Enter a valid phone number.")
        if vehicle not in VehicleType.values:
            raise BusinessError("Choose a valid vehicle type.")
        if User.objects.filter(email__iexact=email).exists():
            raise BusinessError("An account with this email already exists. Try signing in instead.")
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            raise BusinessError(" ".join(exc.messages))
        user = User.objects.create_user(email=email, password=password, name=name, role=Role.DELIVERY)
        DeliveryPartner.objects.create(user=user, phone=phone, vehicle_type=vehicle, vehicle_number=str(d.get("vehicle_number", "")).strip().upper()[:20],
                                       approval=PartnerApproval.PENDING, is_available=False)
        record_activity(user, UserActivity.Kind.ACCOUNT, "register", "Applied to become a delivery partner", request)
        notify_admins_safely("info", "New delivery partner application", f"{name} ({phone}) applied to deliver for SmartCart.", "/admin/delivery")
        return Response({"message": "Application received. We will review it and email you."}, status=201)


class PartnerRouteView(APIView):
    """GET /delivery/shipments/<id>/route/?lat=&lng= : directions to the pickup (if not collected yet) and then the customer.

    Never fails just because the order has no pinned location: we look the address up, and if even that fails we still
    hand back a Google Maps link that searches by the address text.
    """

    permission_classes = [IsApprovedPartner]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "delivery_route"

    def get(self, request, pk):
        s = get_object_or_404(Shipment.objects.select_related("order"), pk=pk, partner__user=request.user)
        if s.status not in (ShipmentStatus.ASSIGNED, ShipmentStatus.OUT_FOR_DELIVERY):
            raise BusinessError("Directions are only available for a delivery that is not finished.")
        fresh = services.prepare_shipment(s.pk)  # fills in missing coordinates from the address when it can
        s = fresh or s
        try:
            origin = (float(request.query_params["lat"]), float(request.query_params["lng"]))
            if not (-90 <= origin[0] <= 90 and -180 <= origin[1] <= 180):
                raise ValueError
        except (KeyError, ValueError):
            origin = None
        last_seen = (float(s.last_lat), float(s.last_lng)) if s.last_lat is not None and s.last_lng is not None else None
        pickup = (float(s.pickup_lat), float(s.pickup_lng)) if s.pickup_lat is not None and s.pickup_lng is not None else None
        dest = (float(s.dest_lat), float(s.dest_lng)) if s.dest_lat is not None and s.dest_lng is not None else None
        needs_pickup = s.status == ShipmentStatus.ASSIGNED and (pickup is not None or bool(s.pickup_address))
        start = origin or last_seen

        def place(point, address):
            return f"{point[0]},{point[1]}" if point else quote(address or "")

        gmaps = "https://www.google.com/maps/dir/?api=1&travelmode=driving&dir_action=navigate&destination=" + place(dest, s.dest_address)
        if start:
            gmaps += f"&origin={start[0]},{start[1]}"
        if needs_pickup:
            gmaps += "&waypoints=" + place(pickup, s.pickup_address)
        # Rider's position unknown (GPS off or not allowed yet): still show the pickup -> drop route so the job can be previewed.
        preview = start is None and pickup is not None and dest is not None
        base = {"stage": "to_pickup" if needs_pickup else "to_customer", "google_maps_url": gmaps, "preview": preview,
                "destination": {"lat": dest[0], "lng": dest[1]} if dest else None,
                "pickup": {"lat": pickup[0], "lng": pickup[1]} if pickup else None}
        if dest is None:
            return Response({**base, "provider": "none", "distance_m": None, "duration_s": None, "geometry": [], "steps": [], "legs": [],
                             "approximate": True, "message": "This order has no pinned map location, so there is no route preview here. Open Google Maps: it will search by the delivery address."})
        points, labels = [start or pickup or dest], []
        if needs_pickup and pickup and not preview:
            points.append(pickup)
            labels.append("the pickup point")
        points.append(dest)
        labels.append("the customer")
        if len(points) == 2 and points[0] == points[1]:
            raise BusinessError("You are already at the destination.")
        out = routing.get_route(points, labels)
        approximate = s.dest_source == "geocoded"
        return Response({**out, **base, "approximate": approximate,
                         "message": "The customer's location was found from the address and may be slightly off. Confirm with the customer." if approximate else ""})


def _range_start(key, now):
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return {"today": today, "7d": today - timedelta(days=6), "30d": today - timedelta(days=29)}.get(key)


class PartnerStatsView(APIView):
    """Home screen and Earnings tab numbers."""

    permission_classes = [IsApprovedPartner]

    def get(self, request):
        partner = get_object_or_404(DeliveryPartner, user=request.user)
        now = timezone.now()
        local = timezone.localtime(now)
        today = local.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start, month_start = today - timedelta(days=6), today.replace(day=1)
        done = Shipment.objects.filter(partner=partner, status=ShipmentStatus.DELIVERED, delivered_at__isnull=False)

        def totals(qs):
            a = qs.aggregate(n=Count("id"), fee=Sum("partner_fee"))
            return {"deliveries": a["n"] or 0, "earnings": float(a["fee"] or 0)}

        def cash(since):
            """Cash-on-delivery money collected (whole order totals of COD orders this partner delivered since `since`)."""
            total = Order.objects.filter(payment_method="cod", shipments__in=done.filter(delivered_at__gte=since)).distinct().aggregate(t=Sum("total"))["t"]
            return float(total or Decimal("0"))

        by_day = {}
        for delivered, fee in done.filter(delivered_at__gte=week_start).values_list("delivered_at", "partner_fee"):
            d = timezone.localtime(delivered).date()
            row = by_day.setdefault(d, [0, Decimal("0")])
            row[0] += 1
            row[1] += fee
        week = [{"date": str(week_start.date() + timedelta(days=i)), "deliveries": by_day.get(week_start.date() + timedelta(days=i), [0, 0])[0],
                 "earnings": float(by_day.get(week_start.date() + timedelta(days=i), [0, 0])[1])} for i in range(7)]
        active = Shipment.objects.filter(partner=partner, status__in=(ShipmentStatus.ASSIGNED, ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.FAILED_ATTEMPT, ShipmentStatus.RETURNING)).count()
        from adminpanel.models import PlatformSetting
        from .models import ReturnPickup
        pk_done = ReturnPickup.objects.filter(partner=partner, status="delivered", delivered_at__isnull=False)
        pickup_fees = float(pk_done.aggregate(t=Sum("partner_fee"))["t"] or 0)
        earned_all = totals(done)["earnings"] + pickup_fees
        paid = float(PartnerPayout.objects.filter(partner=partner).aggregate(t=Sum("amount"))["t"] or 0)
        return Response({
            "balance": {"earned": earned_all, "paid": paid, "owed": round(earned_all - paid, 2)},
            "payouts": [{"amount": float(p.amount), "reference": p.reference, "created_at": p.created_at} for p in partner.payouts.all()[:5]],
            "own_rider": partner.seller_id is not None,
            "seller_name": partner.seller.name if partner.seller_id else "",
            "today": {**totals(done.filter(delivered_at__gte=today)), "cash": cash(today)},
            "week": {**totals(done.filter(delivered_at__gte=week_start)), "cash": cash(week_start), "days": week},
            "month": {**totals(done.filter(delivered_at__gte=month_start)), "cash": cash(month_start)},
            "all_time": totals(done),
            "return_pickups": {"count": pk_done.count(), "earnings": pickup_fees},
            "active": active + ReturnPickup.objects.filter(partner=partner, status__in=("assigned", "in_transit", "failed_attempt")).count(), "fee_per_delivery": float(PlatformSetting.load().delivery_partner_fee),
        })


class PartnerHistoryView(APIView):
    """Finished deliveries, newest first. ?range=today|7d|30d|all  ?page=1"""

    permission_classes = [IsApprovedPartner]

    def get(self, request):
        qs = (Shipment.objects.filter(partner__user=request.user, status__in=(ShipmentStatus.DELIVERED, ShipmentStatus.CANCELLED))
              .select_related("order").prefetch_related("items").order_by("-updated_at"))
        since = _range_start(request.query_params.get("range", "all"), timezone.now())
        if since:
            qs = qs.filter(updated_at__gte=since)
        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except ValueError:
            page = 1
        count = qs.count()
        rows = []
        for s in qs[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]:
            core = shipment_core(s)
            rows.append({"id": s.id, "code": s.code, "order_code": core["order_code"], "status": s.status, "address": s.dest_address,
                         "items": sum(i["quantity"] for i in core["items"]), "fee": float(s.partner_fee), "finished_at": s.delivered_at or s.updated_at})
        return Response({"count": count, "page": page, "page_size": PAGE_SIZE, "results": rows})
