import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from adminpanel.permissions import IsAnyAdmin, IsSuperAdmin
from adminpanel.views import AdminPagination
from shop.models import Order
from shop.notifications import notify_admins_safely, notify_safely
from shop.serializers import BusinessError
from users.audit import log_action
from users.models import Role, User
from users.permissions import IsCustomer, IsDeliveryPartner, IsSeller

from . import services
from .pincode import check_pincode
from .permissions import IsApprovedPartner
from .models import ACTIVE_STATUSES, DeliveryPartner, PartnerApproval, Shipment, ShipmentStatus, VehicleType
from .serializers import customer_payload, partner_payload, partner_row, staff_payload

PHONE_RE = re.compile(r"\+?[0-9 ()-]{7,20}")


def shipment_qs():
    return Shipment.objects.select_related("order", "seller", "partner__user").prefetch_related("items")


def partners_with_load():
    return (
        DeliveryPartner.objects.select_related("user")
        .annotate(active_count=Count("shipments", filter=Q(shipments__status__in=ACTIVE_STATUSES), distinct=True))
    )


# ---------------------------------------------------------------- customer

class OrderTrackingView(APIView):
    """Polled every ~10 seconds by the customer's map page."""

    permission_classes = [IsCustomer]

    def get(self, request, pk):
        order = get_object_or_404(Order, pk=pk, user=request.user)
        shipments = shipment_qs().filter(order=order).live().exclude(status=ShipmentStatus.CANCELLED)
        return Response({
            "order_id": order.id,
            "order_code": order.code,
            "destination": {
                "lat": float(order.latitude) if order.latitude is not None else None,
                "lng": float(order.longitude) if order.longitude is not None else None,
            },
            "shipments": [customer_payload(s) for s in shipments],
        })


# ---------------------------------------------------------------- delivery partner

class PartnerMeView(APIView):
    permission_classes = [IsDeliveryPartner]

    def _payload(self, user):
        from django.conf import settings

        partner = get_object_or_404(DeliveryPartner.objects.select_related("user"), user=user)
        return {**partner_row(partner), "simulation_allowed": bool(getattr(settings, "DELIVERY_ALLOW_SIMULATION", False))}

    def get(self, request):
        return Response(self._payload(request.user))

    def patch(self, request):
        partner = get_object_or_404(DeliveryPartner, user=request.user)
        if "is_available" in request.data:
            if not isinstance(request.data["is_available"], bool):
                raise BusinessError("is_available must be true or false.")
            if request.data["is_available"] and partner.approval != PartnerApproval.APPROVED:
                raise BusinessError("You can go on duty once your application is approved.")
            partner.is_available = request.data["is_available"]
        if "vehicle_type" in request.data:
            if request.data["vehicle_type"] not in VehicleType.values:
                raise BusinessError("Choose a valid vehicle type.")
            partner.vehicle_type = request.data["vehicle_type"]
        if "vehicle_number" in request.data:
            partner.vehicle_number = str(request.data["vehicle_number"]).strip().upper()[:20]
        phone = request.data.get("phone")
        if phone is not None:
            if not PHONE_RE.fullmatch(str(phone)):
                raise BusinessError("Enter a valid phone number.")
            partner.phone = str(phone)
        partner.save()
        return Response(self._payload(request.user))


class PartnerShipmentListView(APIView):
    permission_classes = [IsApprovedPartner]

    def get(self, request):
        qs = shipment_qs().filter(partner__user=request.user).live()
        active = qs.filter(status__in=(ShipmentStatus.ASSIGNED, ShipmentStatus.OUT_FOR_DELIVERY))
        done = qs.filter(status=ShipmentStatus.DELIVERED).order_by("-delivered_at")[:15]
        return Response({"active": [partner_payload(s) for s in active], "recent": [partner_payload(s) for s in done]})


class PartnerShipmentDetailView(APIView):
    permission_classes = [IsApprovedPartner]

    def get(self, request, pk):
        s = get_object_or_404(shipment_qs(), pk=pk, partner__user=request.user)
        return Response(partner_payload(s))


class PartnerStartView(APIView):
    permission_classes = [IsApprovedPartner]

    def post(self, request, pk):
        services.start_delivery(pk, request.user)
        return Response(partner_payload(get_object_or_404(shipment_qs(), pk=pk)))


class PartnerPingView(APIView):
    permission_classes = [IsApprovedPartner]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "delivery_ping"

    def post(self, request, pk):
        shipment, stored = services.record_ping(
            pk, request.user, request.data.get("lat"), request.data.get("lng"),
            accuracy=request.data.get("accuracy"), simulated=bool(request.data.get("simulated")),
        )
        return Response({"stored": stored, "eta": shipment.eta})


class PartnerDeliverView(APIView):
    permission_classes = [IsApprovedPartner]

    def post(self, request, pk):
        services.complete_delivery(pk, request.user, request.data.get("otp"))
        return Response({
            "message": "Delivered. Great work!",
            "shipment": partner_payload(get_object_or_404(shipment_qs(), pk=pk)),
        })


# ---------------------------------------------------------------- seller

class SellerPickupView(APIView):
    """Where partners collect this seller's parcels."""

    permission_classes = [IsSeller]

    @staticmethod
    def _payload(profile):
        return {
            "pickup_address": getattr(profile, "pickup_address", ""),
            "pickup_lat": float(profile.pickup_lat) if getattr(profile, "pickup_lat", None) is not None else None,
            "pickup_lng": float(profile.pickup_lng) if getattr(profile, "pickup_lng", None) is not None else None,
        }

    def get(self, request):
        from users.models import SellerProfile

        return Response(self._payload(SellerProfile.objects.filter(user=request.user).first()))

    def patch(self, request):
        from users.models import SellerProfile, SellerStatus

        try:
            lat, lng = round(float(request.data.get("pickup_lat")), 6), round(float(request.data.get("pickup_lng")), 6)
        except (TypeError, ValueError):
            raise BusinessError("Drop a pin on the map to set your pickup point.")
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise BusinessError("That location is out of range.")
        profile, _ = SellerProfile.objects.get_or_create(user=request.user, defaults={"status": SellerStatus.APPROVED})
        profile.pickup_lat, profile.pickup_lng = lat, lng
        profile.pickup_address = str(request.data.get("pickup_address", "")).strip()[:300]
        profile.save(update_fields=["pickup_lat", "pickup_lng", "pickup_address", "updated_at"])
        return Response(self._payload(profile))


class SellerShipmentListView(APIView):
    permission_classes = [IsSeller]

    def get(self, request):
        qs = shipment_qs().filter(seller=request.user).live().exclude(status=ShipmentStatus.CANCELLED)
        return Response({
            "results": [staff_payload(s) for s in qs[:100]],
            "partners": [partner_row(p, p.active_count) for p in partners_with_load().filter(user__is_active=True, is_available=True, approval=PartnerApproval.APPROVED)],
        })


class SellerAssignView(APIView):
    permission_classes = [IsSeller]

    @transaction.atomic
    def post(self, request, pk):
        s = services.assign_partner(pk, request.data.get("partner_id"), seller=request.user)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


# ---------------------------------------------------------------- admin

class AdminPartnerListCreateView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request):
        qs = partners_with_load().order_by("user__name")
        if request.query_params.get("approval") in PartnerApproval.values:
            qs = qs.filter(approval=request.query_params["approval"])
        return Response([partner_row(p, p.active_count) for p in qs])

    @transaction.atomic
    def post(self, request):
        if not IsSuperAdmin().has_permission(request, self):
            self.permission_denied(request)
        d = request.data
        name, email = str(d.get("name", "")).strip(), str(d.get("email", "")).strip().lower()
        phone, password = str(d.get("phone", "")).strip(), str(d.get("password", ""))
        vehicle = d.get("vehicle_type", VehicleType.BIKE)
        if not (2 <= len(name) <= 150):
            raise BusinessError("Enter the partner's name.")
        try:
            validate_email(email)
        except DjangoValidationError:
            raise BusinessError("Enter a valid email address.")
        if not PHONE_RE.fullmatch(phone):
            raise BusinessError("Enter a valid phone number.")
        if vehicle not in VehicleType.values:
            raise BusinessError("Choose a valid vehicle type.")
        if User.objects.filter(email__iexact=email).exists():
            raise BusinessError("An account with this email already exists.")
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            raise BusinessError(" ".join(exc.messages))
        user = User.objects.create_user(email=email, password=password, name=name, role=Role.DELIVERY)
        partner = DeliveryPartner.objects.create(
            user=user, phone=phone, vehicle_type=vehicle, vehicle_number=str(d.get("vehicle_number", "")).strip()[:20],
            must_change_password=True,  # the admin chose this password, so the partner must replace it before working
        )
        log_action(request, "delivery.partner_created", user, email=email)
        return Response(partner_row(partner, 0), status=201)


class AdminPartnerDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        partner = get_object_or_404(DeliveryPartner.objects.select_related("user"), pk=pk)
        d, changes = request.data, {}
        if "is_active" in d:
            if not isinstance(d["is_active"], bool):
                raise BusinessError("is_active must be true or false.")
            if not d["is_active"] and partner.shipments.filter(status=ShipmentStatus.OUT_FOR_DELIVERY).exists():
                raise BusinessError("This partner has a delivery on the road. Wait until it is finished.")
            partner.user.is_active = d["is_active"]
            partner.user.save(update_fields=["is_active", "updated_at"])
            changes["is_active"] = d["is_active"]
        if "is_available" in d and isinstance(d["is_available"], bool):
            partner.is_available = d["is_available"]
            changes["is_available"] = d["is_available"]
        if "approval" in d:
            if d["approval"] not in (PartnerApproval.APPROVED, PartnerApproval.REJECTED):
                raise BusinessError("approval must be approved or rejected.")
            partner.approval = d["approval"]
            partner.approval_note = str(d.get("approval_note", "")).strip()[:300]
            partner.is_available = d["approval"] == PartnerApproval.APPROVED
            changes["approval"] = d["approval"]
            notify_safely(partner.user, "info", "Your delivery partner application was approved" if partner.approval == PartnerApproval.APPROVED else "Your delivery partner application was not approved",
                          partner.approval_note or ("Sign in and go on duty to start." if partner.approval == PartnerApproval.APPROVED else "Contact SmartCart support for details."), "/delivery")
        if "phone" in d:
            if not PHONE_RE.fullmatch(str(d["phone"])):
                raise BusinessError("Enter a valid phone number.")
            partner.phone = str(d["phone"])
            changes["phone"] = partner.phone
        if "vehicle_type" in d:
            if d["vehicle_type"] not in VehicleType.values:
                raise BusinessError("Choose a valid vehicle type.")
            partner.vehicle_type = d["vehicle_type"]
            changes["vehicle_type"] = partner.vehicle_type
        if "vehicle_number" in d:
            partner.vehicle_number = str(d["vehicle_number"]).strip()[:20]
            changes["vehicle_number"] = partner.vehicle_number
        partner.save()
        if changes:
            log_action(request, "delivery.partner_updated", partner.user, **changes)
        return Response(partner_row(partner))


class AdminShipmentListView(APIView):
    permission_classes = [IsAnyAdmin]
    pagination_class = AdminPagination

    def get(self, request):
        qs = shipment_qs().live()
        status = request.query_params.get("status")
        if status in ShipmentStatus.values:
            qs = qs.filter(status=status)
        q = (request.query_params.get("q") or "").strip()
        if q:
            m = re.fullmatch(r"(?:ORD-)?0*(\d+)", q, re.IGNORECASE)
            cond = Q(order__shipping_name__icontains=q) | Q(partner__user__name__icontains=q)
            if m:
                cond |= Q(order_id=int(m.group(1)))
            qs = qs.filter(cond)
        paginator = AdminPagination()
        page = paginator.paginate_queryset(qs.order_by("-created_at"), request, view=self)
        return paginator.get_paginated_response([staff_payload(s) for s in page])


class AdminLiveView(APIView):
    """Every shipment currently on the road, for the admin live map."""

    permission_classes = [IsAnyAdmin]

    def get(self, request):
        qs = shipment_qs().live().filter(status=ShipmentStatus.OUT_FOR_DELIVERY)
        return Response({"results": [staff_payload(s) for s in qs[:200]]})


class AdminAssignView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        s = services.assign_partner(pk, request.data.get("partner_id"))
        log_action(request, "delivery.assigned", s, order=s.order.code, partner=s.partner.user.email)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminResetOtpView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        s = services.reset_otp(pk)
        log_action(request, "delivery.otp_reset", s, order=s.order.code)
        return Response({"message": "A new delivery code was generated. The customer can see it in the app."})


class PincodeCheckView(APIView):
    """Public: can we deliver to this PIN, and roughly when would it arrive?"""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "pincode_check"

    def get(self, request):
        result = check_pincode(request.query_params.get("pin"))
        for key in ("earliest", "latest"):
            result[key] = result[key].isoformat() if result[key] else None
        return Response(result)
