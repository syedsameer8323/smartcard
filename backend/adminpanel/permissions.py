from rest_framework.permissions import BasePermission

from users.models import Role

from .models import AdminLevel


def admin_level(user):
    """Admins without an AdminAccess row (e.g. created by create_admin) are super admins."""
    access = getattr(user, "admin_access", None)
    return access.level if access else AdminLevel.SUPER


class IsAnyAdmin(BasePermission):
    """Any admin account, including limited support staff (read-only areas and support tickets)."""

    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and u.role == Role.ADMIN)


class IsSuperAdmin(IsAnyAdmin):
    """Full admins only: anything that changes data, money or settings."""

    def has_permission(self, request, view):
        return super().has_permission(request, view) and admin_level(request.user) == AdminLevel.SUPER
