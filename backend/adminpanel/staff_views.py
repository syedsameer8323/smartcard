"""Admin accounts: who am I, and (super admins only) manage support staff."""
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.serializers import BusinessError
from users.audit import log_action
from users.models import Role, User

from .models import AdminAccess, AdminLevel
from .permissions import IsAnyAdmin, IsSuperAdmin, admin_level


def staff_row(user):
    return {"id": user.id, "name": user.name, "email": user.email, "level": admin_level(user),
            "is_active": user.is_active, "last_login": user.last_login, "created_at": user.created_at}


class AdminMeView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request):
        return Response(staff_row(request.user))


def other_active_supers(excluding):
    return User.objects.filter(role=Role.ADMIN, is_active=True).filter(
        Q(admin_access__isnull=True) | Q(admin_access__level=AdminLevel.SUPER)).exclude(pk=excluding.pk).exists()


class AdminStaffListCreateView(APIView):
    permission_classes = [IsSuperAdmin]

    def get(self, request):
        admins = User.objects.filter(role=Role.ADMIN).select_related("admin_access").order_by("created_at")
        return Response([staff_row(u) for u in admins])

    @transaction.atomic
    def post(self, request):
        name = str(request.data.get("name", "")).strip()
        email = str(request.data.get("email", "")).strip().lower()
        password = str(request.data.get("password", ""))
        level = request.data.get("level", AdminLevel.SUPPORT)
        if not (2 <= len(name) <= 150):
            raise BusinessError("Enter the person's name.")
        try:
            validate_email(email)
        except DjangoValidationError:
            raise BusinessError("Enter a valid email address.")
        if level not in AdminLevel.values:
            raise BusinessError("Choose a valid access level.")
        if User.objects.filter(email__iexact=email).exists():
            raise BusinessError("An account with this email already exists.")
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            raise BusinessError(" ".join(exc.messages))
        user = User.objects.create_user(email=email, password=password, name=name, role=Role.ADMIN)
        AdminAccess.objects.create(user=user, level=level)
        log_action(request, "staff.created", user, email=email, level=level)
        return Response(staff_row(User.objects.select_related("admin_access").get(pk=user.pk)), status=201)


class AdminStaffDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        user = get_object_or_404(User.objects.select_for_update(), pk=pk, role=Role.ADMIN)
        if user.pk == request.user.pk:
            raise BusinessError("You cannot change your own access.")
        changes = {}
        if "level" in request.data:
            level = request.data["level"]
            if level not in AdminLevel.values:
                raise BusinessError("Choose a valid access level.")
            if level != admin_level(user):
                if admin_level(user) == AdminLevel.SUPER and not other_active_supers(user):
                    raise BusinessError("There must always be at least one active super admin.")
                AdminAccess.objects.update_or_create(user=user, defaults={"level": level})
                changes["level"] = level
        if "is_active" in request.data:
            active = request.data["is_active"]
            if not isinstance(active, bool):
                raise BusinessError("is_active must be true or false.")
            if active != user.is_active:
                if not active and admin_level(user) == AdminLevel.SUPER and not other_active_supers(user):
                    raise BusinessError("There must always be at least one active super admin.")
                user.is_active = active
                user.save(update_fields=["is_active", "updated_at"])
                changes["is_active"] = active
        if changes:
            log_action(request, "staff.updated", user, email=user.email, **changes)
        return Response(staff_row(User.objects.select_related("admin_access").get(pk=pk)))
