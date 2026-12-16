"""Customer in-app notifications: one helper to create them, two endpoints to read them."""
import logging

from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import Role, User
from users.permissions import IsCustomer

from .models import CustomerNotification

logger = logging.getLogger(__name__)

KEEP_LATEST = 40  # per person; older ones are pruned when a new one arrives


def notify(user, kind, title, message="", link="", email=None):
    """Create a notification for `user` (ignored for guests / missing users).

    Important ones are also emailed: see shop/notification_emails.py for the list. email=True/False overrides that."""
    if user is None or not getattr(user, "pk", None):
        return None
    note = CustomerNotification.objects.create(user=user, kind=kind, title=title[:160], message=message[:500], link=link[:200])
    stale = CustomerNotification.objects.filter(user=user).order_by("-created_at", "-id").values_list("id", flat=True)[KEEP_LATEST:]
    stale = list(stale)
    if stale:
        CustomerNotification.objects.filter(id__in=stale).delete()
    if email is not False:
        from .notification_emails import email_for_notification
        email_for_notification(user, title, message, link, force=email is True)
    return note


def notify_admins(kind, title, message="", link=""):
    """Notify every active admin account (new seller applications, returns, support tickets ...)."""
    for admin in User.objects.filter(role=Role.ADMIN, is_active=True):
        notify(admin, kind, title, message, link)


def notify_safely(user, kind, title, message="", link="", email=None):
    """notify() for places where a notification problem must never undo the real action (a payout, an approval ...)."""
    try:
        return notify(user, kind, title, message, link, email=email)
    except Exception:  # noqa: BLE001
        logger.exception("Could not notify user %s: %s", getattr(user, "pk", None), title)
        return None


def notify_admins_safely(kind, title, message="", link=""):
    try:
        notify_admins(kind, title, message, link)
    except Exception:  # noqa: BLE001
        logger.exception("Could not notify admins: %s", title)


def serialize(n):
    return {"id": n.id, "kind": n.kind, "title": n.title, "message": n.message, "link": n.link,
            "is_read": n.is_read, "created_at": n.created_at.isoformat()}


class NotificationListView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        qs = CustomerNotification.objects.filter(user=request.user)
        unread = qs.filter(is_read=False).count()
        return Response({"unread": unread, "results": [serialize(n) for n in qs[:20]]})


class NotificationReadView(APIView):
    """Mark some (`ids`) or all (`all: true`) notifications as read."""

    permission_classes = [IsCustomer]

    def post(self, request):
        qs = CustomerNotification.objects.filter(user=request.user, is_read=False)
        ids = request.data.get("ids")
        if request.data.get("all") is True:
            pass
        elif isinstance(ids, list) and all(isinstance(i, int) for i in ids):
            qs = qs.filter(id__in=ids)
        else:
            return Response({"message": "Send ids or all: true."}, status=400)
        qs.update(is_read=True)
        return Response({"unread": CustomerNotification.objects.filter(user=request.user, is_read=False).count()})


class InboxListView(APIView):
    """The notification bell for every role (customer, seller, admin, delivery partner)."""

    def get(self, request):
        qs = CustomerNotification.objects.filter(user=request.user)
        unread = qs.filter(is_read=False).count()
        return Response({"unread": unread, "results": [serialize(n) for n in qs[:30]]})


class InboxReadView(APIView):
    """Mark some (`ids`) or all (`all: true`) of my notifications as read."""

    def post(self, request):
        qs = CustomerNotification.objects.filter(user=request.user, is_read=False)
        ids = request.data.get("ids")
        if request.data.get("all") is True:
            pass
        elif isinstance(ids, list) and all(isinstance(i, int) for i in ids):
            qs = qs.filter(id__in=ids)
        else:
            return Response({"message": "Send ids or all: true."}, status=400)
        qs.update(is_read=True)
        return Response({"unread": CustomerNotification.objects.filter(user=request.user, is_read=False).count()})
