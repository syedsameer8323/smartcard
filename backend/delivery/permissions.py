from rest_framework.exceptions import PermissionDenied

from users.permissions import IsDeliveryPartner

from .models import DeliveryPartner, PartnerApproval


class IsApprovedPartner(IsDeliveryPartner):
    """A delivery partner whose application is approved and who has replaced any temporary password."""

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        partner = DeliveryPartner.objects.filter(user=request.user).only("approval", "must_change_password").first()
        if partner is None:
            return False
        if partner.approval != PartnerApproval.APPROVED:
            raise PermissionDenied("Your delivery partner application has not been approved yet.")
        if partner.must_change_password:
            raise PermissionDenied("Please set a new password before you start deliveries.")
        return True
