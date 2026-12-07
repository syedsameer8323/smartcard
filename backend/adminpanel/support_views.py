"""Support tickets: customers, sellers and delivery partners raise them, admin staff answer them."""
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import BusinessError
from shop.notifications import notify_admins_safely, notify_safely
from users.activity import record_activity
from users.models import Role, UserActivity

from .models import SupportTicket, TicketMessage
from .permissions import IsAnyAdmin
from .views import AdminPagination

MAX_OPEN_TICKETS = 10


class IsCustomerOrSeller(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and u.role in (Role.CUSTOMER, Role.SELLER, Role.DELIVERY))


class MessageSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.name", read_only=True, default="SmartCart support")

    class Meta:
        model = TicketMessage
        fields = ("id", "author_name", "is_staff", "body", "created_at")
        read_only_fields = fields


class TicketSerializer(serializers.ModelSerializer):
    order_code = serializers.SerializerMethodField()
    user_name = serializers.CharField(source="user.name", read_only=True)
    user_email = serializers.CharField(source="user.email", read_only=True)
    user_role = serializers.CharField(source="user.role", read_only=True)

    class Meta:
        model = SupportTicket
        fields = ("id", "subject", "category", "status", "order_id", "order_code", "user_name", "user_email", "user_role", "created_at", "updated_at")
        read_only_fields = fields

    def get_order_code(self, obj):
        return obj.order.code if obj.order_id else None


class TicketDetailSerializer(TicketSerializer):
    messages = MessageSerializer(many=True, read_only=True)

    class Meta(TicketSerializer.Meta):
        fields = TicketSerializer.Meta.fields + ("messages",)
        read_only_fields = fields


def clean_body(request, minimum=2):
    body = str(request.data.get("body", "")).strip()
    if len(body) < minimum:
        raise BusinessError("Please write a message.")
    if len(body) > 2000:
        raise BusinessError("Messages can be at most 2000 characters.")
    return body


def own_tickets(user):
    return SupportTicket.objects.select_related("user", "order").filter(user=user)


class TicketListCreateView(APIView):
    permission_classes = [IsCustomerOrSeller]

    def get(self, request):
        return Response(TicketSerializer(own_tickets(request.user), many=True).data)

    @transaction.atomic
    def post(self, request):
        user = request.user
        subject = str(request.data.get("subject", "")).strip()
        message = str(request.data.get("message", "")).strip()
        category = request.data.get("category") or SupportTicket.Category.OTHER
        if not (3 <= len(subject) <= 160):
            raise BusinessError("Give your request a short subject (3 to 160 characters).")
        if not (5 <= len(message) <= 2000):
            raise BusinessError("Describe the problem in 5 to 2000 characters.")
        if category not in SupportTicket.Category.values:
            raise BusinessError("Choose a valid category.")
        if own_tickets(user).filter(status__in=("open", "pending")).count() >= MAX_OPEN_TICKETS:
            raise BusinessError("You have too many open requests. Please wait for replies or close one first.")
        order = None
        if request.data.get("order_id"):
            lookup = (Q(user=user) if user.role == Role.CUSTOMER else Q(items__seller=user) if user.role == Role.SELLER
                      else Q(shipments__partner__user=user))
            order = Order.objects.filter(lookup, pk=request.data["order_id"]).distinct().first()
            if not order:
                raise BusinessError("We couldn't find that order on your account.")
        ticket = SupportTicket.objects.create(user=user, order=order, subject=subject, category=category)
        TicketMessage.objects.create(ticket=ticket, author=user, is_staff=False, body=message)
        record_activity(user, UserActivity.Kind.SUPPORT, "ticket.created", f"Opened support request: {subject}", request)
        notify_admins_safely("info", "New support request", f"{user.name}: {subject}", f"/admin/support/{ticket.pk}")
        return Response(TicketDetailSerializer(own_tickets(user).prefetch_related("messages__author").get(pk=ticket.pk)).data, status=201)


class TicketDetailView(APIView):
    permission_classes = [IsCustomerOrSeller]

    def get(self, request, pk):
        ticket = get_object_or_404(own_tickets(request.user).prefetch_related("messages__author"), pk=pk)
        return Response(TicketDetailSerializer(ticket).data)


class TicketReplyView(APIView):
    permission_classes = [IsCustomerOrSeller]

    @transaction.atomic
    def post(self, request, pk):
        ticket = get_object_or_404(own_tickets(request.user), pk=pk)
        if ticket.status == SupportTicket.Status.CLOSED:
            raise BusinessError("This request is closed. Please open a new one.")
        TicketMessage.objects.create(ticket=ticket, author=request.user, is_staff=False, body=clean_body(request))
        ticket.status = SupportTicket.Status.OPEN
        ticket.save(update_fields=["status", "updated_at"])
        return Response(TicketDetailSerializer(own_tickets(request.user).prefetch_related("messages__author").get(pk=pk)).data)


class AdminTicketListView(generics.ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = TicketSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = SupportTicket.objects.select_related("user", "order")
        p = self.request.query_params
        if p.get("status") in SupportTicket.Status.values:
            qs = qs.filter(status=p["status"])
        if p.get("role") in (Role.CUSTOMER, Role.SELLER, Role.DELIVERY):
            qs = qs.filter(user__role=p["role"])
        q = (p.get("q") or "").strip()
        if q:
            cond = Q(subject__icontains=q) | Q(user__email__icontains=q) | Q(user__name__icontains=q)
            if q.isdigit():
                cond |= Q(pk=int(q))
            qs = qs.filter(cond)
        return qs.order_by("-updated_at")


class AdminTicketDetailView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request, pk):
        ticket = get_object_or_404(SupportTicket.objects.select_related("user", "order").prefetch_related("messages__author"), pk=pk)
        return Response(TicketDetailSerializer(ticket).data)


class AdminTicketReplyView(APIView):
    """Reply and/or change the status. A reply alone marks the ticket 'waiting for customer'."""

    permission_classes = [IsAnyAdmin]

    @transaction.atomic
    def post(self, request, pk):
        ticket = get_object_or_404(SupportTicket, pk=pk)
        body = str(request.data.get("body", "")).strip()
        status = request.data.get("status")
        if status is not None and status not in SupportTicket.Status.values:
            raise BusinessError("Unknown status.")
        if not body and status is None:
            raise BusinessError("Write a reply or choose a new status.")
        if body:
            TicketMessage.objects.create(ticket=ticket, author=request.user, is_staff=True, body=clean_body(request))
            status = status or SupportTicket.Status.PENDING
        if status:
            ticket.status = status
        ticket.save(update_fields=["status", "updated_at"])
        if body:
            notify_safely(ticket.user, "info", "Support replied to your request", ticket.subject,
                          {Role.SELLER: "/seller/support", Role.DELIVERY: "/delivery/help"}.get(ticket.user.role, "/support"))
        fresh = SupportTicket.objects.select_related("user", "order").prefetch_related("messages__author").get(pk=pk)
        return Response(TicketDetailSerializer(fresh).data)
