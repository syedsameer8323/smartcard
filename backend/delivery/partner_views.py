"""Delivery partner app: apply, route, earnings and history."""
from datetime import timedelta
from decimal import Decimal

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

from . import routing
from .models import DeliveryPartner, PartnerApproval, Shipment, ShipmentStatus, VehicleType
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
    """GET /delivery/shipments/<id>/route/?lat=&lng= : directions from where the partner is to the pickup (if not collected yet) and the customer."""

    permission_classes = [IsApprovedPartner]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "delivery_route"

    def get(self, request, pk):
        s = get_object_or_404(Shipment.objects.select_related("order"), pk=pk, partner__user=request.user)
        if s.status not in (ShipmentStatus.ASSIGNED, ShipmentStatus.OUT_FOR_DELIVERY):
            raise BusinessError("Directions are only available for a delivery that is not finished.")
        if s.dest_lat is None or s.dest_lng is None:
            raise BusinessError("This order has no map location, so there is no route to show. Use the address.")
        try:
            origin = (float(request.query_params["lat"]), float(request.query_params["lng"]))
            if not (-90 <= origin[0] <= 90 and -180 <= origin[1] <= 180):
                raise ValueError
        except (KeyError, ValueError):
            origin = None
        pickup = (float(s.pickup_lat), float(s.pickup_lng)) if s.pickup_lat is not None and s.pickup_lng is not None else None
        dest = (float(s.dest_lat), float(s.dest_lng))
        needs_pickup = s.status == ShipmentStatus.ASSIGNED and pickup is not None
        last_seen = (float(s.last_lat), float(s.last_lng)) if s.last_lat is not None and s.last_lng is not None else None
        start = origin or last_seen or pickup or dest
        points, labels = [start], []
        if needs_pickup:
            points.append(pickup)
            labels.append("the pickup point")
        points.append(dest)
        labels.append("the customer")
        if len(points) == 2 and points[0] == points[1]:
            raise BusinessError("You are already at the destination.")
        out = routing.get_route(points, labels)
        gmaps = "https://www.google.com/maps/dir/?api=1&travelmode=driving&destination=" + f"{dest[0]},{dest[1]}"
        gmaps += f"&origin={start[0]},{start[1]}"
        if needs_pickup:
            gmaps += f"&waypoints={pickup[0]},{pickup[1]}"
        return Response({**out, "stage": "to_pickup" if needs_pickup else "to_customer", "google_maps_url": gmaps,
                         "destination": {"lat": dest[0], "lng": dest[1]}, "pickup": {"lat": pickup[0], "lng": pickup[1]} if pickup else None})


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
        active = Shipment.objects.filter(partner=partner, status__in=(ShipmentStatus.ASSIGNED, ShipmentStatus.OUT_FOR_DELIVERY)).count()
        from adminpanel.models import PlatformSetting
        return Response({
            "today": {**totals(done.filter(delivered_at__gte=today)), "cash": cash(today)},
            "week": {**totals(done.filter(delivered_at__gte=week_start)), "cash": cash(week_start), "days": week},
            "month": {**totals(done.filter(delivered_at__gte=month_start)), "cash": cash(month_start)},
            "all_time": totals(done),
            "active": active, "fee_per_delivery": float(PlatformSetting.load().delivery_partner_fee),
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
