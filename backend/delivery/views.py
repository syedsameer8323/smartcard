import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from shop.dblocks import lock_rows
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.shortcuts import get_object_or_404
from rest_framework.parsers import MultiPartParser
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
from .models import ACTIVE_STATUSES, DeliveryPartner, PartnerApproval, PartnerPayout, Shipment, ShipmentStatus, VehicleType
from .geocode import geocode_address
from .serializers import customer_payload, partner_payload, partner_row, seller_payload, staff_payload

PHONE_RE = re.compile(r"\+?[0-9 ()-]{7,20}")


def shipment_qs():
    return Shipment.objects.select_related("order", "seller", "seller__seller_profile", "partner__user").prefetch_related("items")


def partner_money():
    """({partner_id: fees earned on parcels delivered}, {partner_id: payouts recorded}), SmartCart-paid fees only."""
    earned = {r["partner"]: r["t"] for r in Shipment.objects.filter(status="delivered", partner__isnull=False, managed_by="platform").values("partner").annotate(t=Sum("partner_fee"))}
    # Return pickups (reverse logistics) are paid the same way as deliveries.
    from .models import ReturnPickup
    for r in ReturnPickup.objects.filter(status="delivered", partner__isnull=False, managed_by="platform").values("partner").annotate(t=Sum("partner_fee")):
        earned[r["partner"]] = (earned.get(r["partner"]) or 0) + r["t"]
    paid = {r["partner"]: r["t"] for r in PartnerPayout.objects.values("partner").annotate(t=Sum("amount"))}
    return earned, paid


def cash_held_by_partner():
    """{partner_id: cash collected on cash-on-delivery parcels that has not been handed back to SmartCart yet}"""
    rows = (Shipment.objects.filter(status="delivered", partner__isnull=False, managed_by="platform", cod_amount__gt=0, cod_remitted_at__isnull=True)
            .values("partner").annotate(t=Sum("cod_amount")))
    return {r["partner"]: r["t"] for r in rows}


def partners_with_load():
    return (
        DeliveryPartner.objects.select_related("user")
        .annotate(active_count=Count("shipments", filter=Q(shipments__status__in=ACTIVE_STATUSES), distinct=True))
    )


# ---------------------------------------------------------------- customer

@method_decorator(never_cache, name="dispatch")
class OrderTrackingView(APIView):
    """Polled every ~10 seconds by the customer's map page."""

    permission_classes = [IsCustomer]

    def get(self, request, pk):
        services.finalize_due_courier_claims()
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


@method_decorator(never_cache, name="dispatch")
class PartnerShipmentListView(APIView):
    permission_classes = [IsApprovedPartner]

    def get(self, request):
        qs = shipment_qs().filter(partner__user=request.user).live()
        active = qs.filter(status__in=(ShipmentStatus.ASSIGNED, ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.FAILED_ATTEMPT, ShipmentStatus.RETURNING))
        done = qs.filter(status=ShipmentStatus.DELIVERED).order_by("-delivered_at")[:15]
        return Response({"active": [partner_payload(s) for s in active], "recent": [partner_payload(s) for s in done]})


@method_decorator(never_cache, name="dispatch")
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


class PartnerFailedView(APIView):
    """The rider could not deliver: POST reason (see FAIL_REASONS) and an optional note."""

    permission_classes = [IsApprovedPartner]

    def post(self, request, pk):
        s = services.report_failed_attempt(pk, request.user, request.data.get("reason"), request.data.get("note"))
        return Response(partner_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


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
    """The seller's parcels and how far along they are. SmartCart assigns riders and couriers; the seller only packs and hands over."""

    permission_classes = [IsSeller]

    def get(self, request):
        services.finalize_due_courier_claims()
        if request.query_params.get("scope") == "returns":
            # Parcels that could not be delivered and are coming back, or already came back. (A returned parcel's order was
            # cancelled, so the normal list below, which only shows parcels with live items, never includes it.)
            back = (ShipmentStatus.FAILED_ATTEMPT, ShipmentStatus.RETURNING, ShipmentStatus.RETURNED)
            qs = shipment_qs().filter(seller=request.user, status__in=back).order_by("-updated_at")
            return Response({"results": [seller_payload(s) for s in qs[:50]]})
        qs = shipment_qs().filter(seller=request.user).live().exclude(status=ShipmentStatus.CANCELLED)
        return Response({"results": [seller_payload(s) for s in qs[:100]]})


# ---------------------------------------------------------------- admin

class AdminPartnerListCreateView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request):
        qs = partners_with_load().filter(seller__isnull=True).order_by("user__name")   # SmartCart's own pool (sellers' private riders aren't listed here)
        if request.query_params.get("approval") in PartnerApproval.values:
            qs = qs.filter(approval=request.query_params["approval"])
        earned, paid = partner_money()
        held = cash_held_by_partner()
        rows = []
        for p in qs:
            row = partner_row(p, p.active_count)
            e, d = Decimal(earned.get(p.id) or 0), Decimal(paid.get(p.id) or 0)
            row.update({"earned": float(e), "paid": float(d), "owed": float(e - d), "cash_held": float(held.get(p.id) or 0)})
            rows.append(row)
        return Response(rows)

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
        services.finalize_due_courier_claims()
        qs = shipment_qs().live()
        status = request.query_params.get("status")
        if status in ShipmentStatus.values:
            qs = qs.filter(status=status)
        elif status == "open":   # parcels waiting for a rider or courier, or assigned and not yet picked up
            qs = qs.filter(status__in=(ShipmentStatus.AWAITING_PARTNER, ShipmentStatus.ASSIGNED, ShipmentStatus.FAILED_ATTEMPT, ShipmentStatus.RETURNING))
        if request.query_params.get("cash") == "pending":   # cash-on-delivery money not yet handed back to SmartCart
            qs = qs.filter(status=ShipmentStatus.DELIVERED, cod_amount__gt=0, cod_remitted_at__isnull=True)
        if request.query_params.get("courier") == "unpaid":
            qs = qs.filter(mode="courier", courier_paid_at__isnull=True).exclude(status=ShipmentStatus.CANCELLED).exclude(courier_name="")
        q = (request.query_params.get("q") or "").strip()
        if q:
            m = re.fullmatch(r"(?:ORD-)?0*(\d+)", q, re.IGNORECASE)
            cond = Q(order__shipping_name__icontains=q) | Q(partner__user__name__icontains=q)
            if m:
                cond |= Q(order_id=int(m.group(1)))
            qs = qs.filter(cond)
        paginator = AdminPagination()
        page = paginator.paginate_queryset(qs.order_by("-ready_for_pickup_at", "-created_at"), request, view=self)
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
        s = services.assign_partner(pk, request.data.get("partner_id"), override=True)  # admins know the ground reality
        log_action(request, "delivery.assigned", s, order=s.order.code, partner=s.partner.user.email)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


def _courier_fields(data):
    return {"courier_name": data.get("courier_name"), "tracking_number": data.get("tracking_number"),
            "tracking_url": data.get("tracking_url"), "expected_delivery": data.get("expected_delivery"),
            "courier_cost": data.get("courier_cost")}


class AdminCourierView(APIView):
    """SmartCart books a courier: POST courier_name, tracking_number, [courier_cost], [tracking_url], [expected_delivery]."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        s = services.ship_via_courier(pk, **_courier_fields(request.data))
        log_action(request, "delivery.courier", s, order=s.order.code, courier=s.courier_name, tracking=s.tracking_number, cost=str(s.courier_cost))
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminRetryDeliveryView(APIView):
    """Try a failed delivery again: POST [partner_id] (defaults to the same rider)."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        s = services.retry_delivery(pk, request.data.get("partner_id"))
        log_action(request, "delivery.retry", s, order=s.order.code, partner=s.partner.user.email)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminReturnView(APIView):
    """Send a failed (or courier-held) parcel back to the seller."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        s = services.start_return(pk, reason=str(request.data.get("reason") or ""))
        log_action(request, "delivery.return_started", s, order=s.order.code)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminReturnReceivedView(APIView):
    """The parcel is back with the seller (admin confirms on their behalf)."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        s = services.complete_return(pk)
        log_action(request, "delivery.return_received", s, order=s.order.code)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class SellerReturnReceivedView(APIView):
    """The seller confirms the returned parcel is back. This cancels the order items and restores the stock."""

    permission_classes = [IsSeller]

    def post(self, request, pk):
        s = services.complete_return(pk, seller=request.user)
        return Response(seller_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminAutoAssignView(APIView):
    """Give a waiting parcel to the nearest free rider. If nobody is in range the reply says a courier is needed."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        s, outcome = services.auto_assign(pk)
        if s is None:
            raise BusinessError("Shipment not found.")
        messages = {
            "assigned": f"Assigned to {s.partner.user.name}." if s.partner else "Assigned.",
            "courier": "This parcel is too far for a local rider. Book a courier for it.",
            "no_partner": "No rider on duty within range of the pickup. Book a courier for it.",
            "manual": "The pickup location isn't pinned yet, so please choose a rider yourself.",
            "skipped": "This parcel is not waiting for a rider.",
        }
        if outcome == "assigned":
            log_action(request, "delivery.auto_assigned", s, order=s.order.code, partner=s.partner.user.email)
        return Response({"outcome": outcome, "message": messages[outcome], "shipment": staff_payload(get_object_or_404(shipment_qs(), pk=s.pk))})


class AdminCourierDeliveredView(APIView):
    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        s = services.courier_mark_delivered(pk, by_admin=True)
        log_action(request, "delivery.courier_delivered", s, order=s.order.code)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminCourierClaimView(APIView):
    """SmartCart reports the courier delivered the parcel, with proof. The customer then confirms or disputes it."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        s = services.courier_claim_delivered(pk, proof_url=request.data.get("proof_url"), note=request.data.get("note"))
        log_action(request, "delivery.courier_claim", s, order=s.order.code)
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminCourierPaymentView(APIView):
    """Record that SmartCart paid the courier: POST [amount], [reference]."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        s = services.record_courier_payment(pk, amount=request.data.get("amount"), reference=request.data.get("reference"))
        log_action(request, "delivery.courier_paid", s, order=s.order.code, amount=str(s.courier_cost))
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminCodRemitView(APIView):
    """Record that the rider or courier handed the cash-on-delivery money back to SmartCart: POST [reference]."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        s = services.record_cod_remittance(pk, reference=request.data.get("reference"))
        log_action(request, "delivery.cod_received", s, order=s.order.code, amount=str(s.cod_amount))
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class AdminProofUploadView(APIView):
    """Upload a courier proof-of-delivery image (screenshot or signed receipt). Returns {url}."""

    permission_classes = [IsSuperAdmin]
    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "image_upload"

    def post(self, request):
        import cloudinary
        import cloudinary.uploader
        from catalog.views import MAX_IMAGE_BYTES, _looks_like_image

        file = request.FILES.get("image")
        if file is None:
            raise BusinessError("Please choose an image to upload.")
        if file.size > MAX_IMAGE_BYTES:
            raise BusinessError("That image is too large. Please choose one under 8 MB.")
        head = file.read(12)
        file.seek(0)
        if not _looks_like_image(head):
            raise BusinessError("Only JPG, PNG or WebP images are allowed.")
        if not cloudinary.config().cloud_name:
            raise BusinessError("Image uploads are not set up on the server yet.")
        try:
            result = cloudinary.uploader.upload(file, folder="smartcart/delivery-proof", resource_type="image",
                                                transformation=[{"width": 1600, "height": 1600, "crop": "limit"}, {"quality": "auto"}])
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception("Proof upload failed")
            raise BusinessError("The upload failed. Please try again.")
        return Response({"url": result["secure_url"]})


class AdminDeliveryEconomicsView(APIView):
    """Is delivery paying for itself? Commission and seller delivery fees earned on delivered parcels vs rider and courier costs.

    ?days=30 (default) looks at parcels delivered in the last N days; ?days=0 means all time.
    """

    permission_classes = [IsAnyAdmin]

    def get(self, request):
        from datetime import timedelta
        from django.db.models import DecimalField, ExpressionWrapper, F
        from django.utils import timezone

        from shop.models import OrderItem

        try:
            days = max(0, min(int(request.query_params.get("days", 30)), 3650))
        except ValueError:
            days = 30
        delivered = Shipment.objects.filter(status=ShipmentStatus.DELIVERED)
        item_filter = {"shipments__status": "delivered"}
        if days:
            since = timezone.now() - timedelta(days=days)
            delivered = delivered.filter(delivered_at__gte=since)
            item_filter["shipments__delivered_at__gte"] = since

        money = lambda v: round(float(v or 0), 2)  # noqa: E731
        agg = delivered.aggregate(parcels=Count("id"), partner_fees=Sum("partner_fee"), seller_fees=Sum("seller_fee"), courier_cost=Sum("courier_cost"),
                                  cod=Sum("cod_amount"))
        parcels = agg["parcels"] or 0
        local = delivered.filter(managed_by="platform").count()
        courier = delivered.filter(managed_by="courier").count()
        sales = ExpressionWrapper(F("price") * F("quantity"), output_field=DecimalField(max_digits=14, decimal_places=2))
        commission = ExpressionWrapper(F("price") * F("quantity") * Coalesce(F("commission_rate"), F("seller__seller_profile__commission_rate"), Value(Decimal("0.00")), output_field=DecimalField(max_digits=5, decimal_places=2)) / Decimal("100"),
                                       output_field=DecimalField(max_digits=18, decimal_places=4))
        items = OrderItem.objects.filter(status="delivered", **item_filter).aggregate(sales=Sum(sales), commission=Sum(commission))

        returned = Shipment.objects.filter(status=ShipmentStatus.RETURNED)
        if days:
            returned = returned.filter(returned_at__gte=since)
        back = returned.aggregate(n=Count("id"), rider=Sum("partner_fee"), courier=Sum("courier_cost"))
        from .models import ReturnPickup
        pk = ReturnPickup.objects.filter(status="delivered")
        if days:
            pk = pk.filter(delivered_at__gte=since)
        pk_agg = pk.aggregate(n=Count("id"), rider=Sum("partner_fee"), courier=Sum("courier_cost"))
        pickup_cost = Decimal(pk_agg["rider"] or 0) + Decimal(pk_agg["courier"] or 0)   # collecting customer returns
        revenue = Decimal(items["commission"] or 0) + Decimal(agg["seller_fees"] or 0)
        costs = Decimal(agg["partner_fees"] or 0) + Decimal(agg["courier_cost"] or 0) + Decimal(back["rider"] or 0) + Decimal(back["courier"] or 0) + pickup_cost
        # Money SmartCart still has to pay out, or still has to get back.
        earned, paid = partner_money()
        owed_riders = sum((Decimal(v or 0) for v in earned.values()), Decimal(0)) - sum((Decimal(v or 0) for v in paid.values()), Decimal(0))
        courier_unpaid = Shipment.objects.filter(mode="courier", courier_paid_at__isnull=True, courier_cost__gt=0).exclude(status="cancelled").aggregate(t=Sum("courier_cost"))["t"]
        cash_pending = Shipment.objects.filter(status="delivered", cod_amount__gt=0, cod_remitted_at__isnull=True)
        cash_riders = cash_pending.filter(managed_by="platform").aggregate(t=Sum("cod_amount"))["t"]
        cash_couriers = cash_pending.filter(managed_by="courier").aggregate(t=Sum("cod_amount"))["t"]
        per = lambda v: money(Decimal(v) / parcels) if parcels else 0  # noqa: E731
        return Response({
            "days": days, "parcels": parcels, "local_parcels": local, "courier_parcels": courier,
            "sales": money(items["sales"]), "commission": money(items["commission"]), "seller_delivery_fees": money(agg["seller_fees"]),
            "revenue": money(revenue), "rider_fees": money(agg["partner_fees"]), "courier_costs": money(agg["courier_cost"]),
            "delivery_costs": money(costs), "net": money(revenue - costs),
            "returned_parcels": back["n"] or 0, "returned_cost": money(Decimal(back["rider"] or 0) + Decimal(back["courier"] or 0)),
            "return_pickups": pk_agg["n"] or 0, "return_pickup_cost": money(pickup_cost),
            "per_parcel": {"revenue": per(revenue), "cost": per(costs), "net": per(revenue - costs)},
            "to_pay": {"riders": money(owed_riders), "couriers": money(courier_unpaid)},
            "cash_to_receive": {"from_riders": money(cash_riders), "from_couriers": money(cash_couriers), "total": money(Decimal(cash_riders or 0) + Decimal(cash_couriers or 0))},
        })


class AdminCourierResolveView(APIView):
    """Settle a courier delivery claim: {outcome: "delivered" | "not_delivered", note}."""

    permission_classes = [IsSuperAdmin]

    def post(self, request, pk):
        s = services.admin_resolve_courier(pk, outcome=request.data.get("outcome"), note=request.data.get("note"))
        log_action(request, "delivery.courier_resolved", s, order=s.order.code, outcome=request.data.get("outcome"))
        return Response(staff_payload(get_object_or_404(shipment_qs(), pk=s.pk)))


class CustomerCourierConfirmView(APIView):
    permission_classes = [IsCustomer]

    def post(self, request, pk):
        services.customer_confirm_courier(pk, customer=request.user)
        return Response({"message": "Thanks for confirming. Enjoy your order!"})


class CustomerCourierDisputeView(APIView):
    permission_classes = [IsCustomer]

    def post(self, request, pk):
        services.customer_dispute_courier(pk, customer=request.user, reason=request.data.get("reason"))
        return Response({"message": "Thanks. We've told the seller and SmartCart, and we'll look into it."})


class AdminPartnerPayoutView(APIView):
    """Record money paid to one of SmartCart's riders. You can't pay more than is owed."""

    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request, pk):
        partner = get_object_or_404(lock_rows(DeliveryPartner.objects.select_related("user")), pk=pk, seller__isnull=True)
        try:
            amount = Decimal(str(request.data.get("amount"))).quantize(Decimal("0.01"))
        except (InvalidOperation, TypeError):
            raise BusinessError("Enter the amount paid.")
        if amount <= 0:
            raise BusinessError("The amount must be more than zero.")
        earned, paid = partner_money()
        owed = Decimal(earned.get(partner.id) or 0) - Decimal(paid.get(partner.id) or 0)
        if amount > owed:
            raise BusinessError(f"Only ₹{owed} is owed to {partner.user.name}.")
        payout = PartnerPayout.objects.create(partner=partner, amount=amount, reference=str(request.data.get("reference", ""))[:120],
                                              note=str(request.data.get("note", ""))[:300], created_by=request.user)
        log_action(request, "delivery.payout", payout, partner=partner.user.email, amount=str(amount))
        notify_safely(partner.user, "info", "Payout recorded", f"₹{amount} was paid out to you.", "/delivery/earnings")
        return Response({"id": payout.id, "owed": float(owed - amount)}, status=201)


class PartnerAreaView(APIView):
    """Where the partner works from. PATCH {lat, lng, [label]} or {pincode}, plus optional radius_km (5-60)."""

    permission_classes = [IsDeliveryPartner]

    def patch(self, request):
        partner = get_object_or_404(DeliveryPartner, user=request.user)
        d = request.data
        label = str(d.get("label", "")).strip()[:120]
        if d.get("lat") is not None and d.get("lng") is not None:
            try:
                lat, lng = round(float(d["lat"]), 6), round(float(d["lng"]), 6)
            except (TypeError, ValueError):
                raise BusinessError("That location is not valid.")
        elif d.get("pincode"):
            found = geocode_address("", d["pincode"])
            if not found:
                raise BusinessError("We couldn't find that PIN code on the map. Try \"Use my current location\" instead.")
            lat, lng = found
            label = label or f"PIN {str(d['pincode']).strip()}"
        else:
            raise BusinessError("Share your location or enter a PIN code.")
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise BusinessError("That location is out of range.")
        if "radius_km" in d:
            try:
                radius = int(d["radius_km"])
            except (TypeError, ValueError):
                raise BusinessError("Choose how far you are willing to travel.")
            if not 5 <= radius <= 60:
                raise BusinessError("Your working distance must be between 5 and 60 km.")
            partner.radius_km = radius
        partner.base_lat, partner.base_lng, partner.base_label = lat, lng, label
        partner.save(update_fields=["base_lat", "base_lng", "base_label", "radius_km"])
        return Response(partner_row(partner))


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
