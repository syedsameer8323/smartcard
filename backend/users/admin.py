from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from django.utils import timezone

from .models import AuditLog, SellerProfile, SellerStatus, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("-created_at",)
    list_display = ("email", "name", "role", "is_active", "created_at")
    list_filter = ("role", "is_active")
    search_fields = ("email", "name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("name", "role")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login",)}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "name", "role", "password1", "password2")}),)


@admin.register(SellerProfile)
class SellerProfileAdmin(admin.ModelAdmin):
    list_display = ("store_name", "user", "status", "commission_rate", "reviewed_by", "reviewed_at", "created_at")
    list_filter = ("status",)
    search_fields = ("store_name", "user__email", "user__name")
    readonly_fields = ("reviewed_by", "reviewed_at", "created_at", "updated_at")
    actions = ("approve_sellers", "reject_sellers", "suspend_sellers")

    def _set_status(self, request, queryset, status, label):
        count = queryset.update(status=status, reviewed_by=request.user, reviewed_at=timezone.now())
        self.message_user(request, f"{count} seller(s) {label}.")

    @admin.action(description="Approve selected sellers")
    def approve_sellers(self, request, queryset):
        self._set_status(request, queryset, SellerStatus.APPROVED, "approved")

    @admin.action(description="Reject selected sellers")
    def reject_sellers(self, request, queryset):
        self._set_status(request, queryset, SellerStatus.REJECTED, "rejected")

    @admin.action(description="Suspend selected sellers")
    def suspend_sellers(self, request, queryset):
        self._set_status(request, queryset, SellerStatus.SUSPENDED, "suspended")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "target_type", "target_id", "ip_address")
    list_filter = ("action", "target_type")
    search_fields = ("actor__email", "action", "target_id")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
