"""Customer in-app notifications: one helper to create them, two endpoints to read them."""
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permissions import IsCustomer

from .models import CustomerNotification

KEEP_LATEST = 40  # per customer; older ones are pruned when a new one arrives


def notify(user, kind, title, message="", link=""):
    """Create a notification for `user` (ignored for guests / missing users)."""
    if user is None or not getattr(user, "pk", None):
        return None
    note = CustomerNotification.objects.create(user=user, kind=kind, title=title[:160], message=message[:500], link=link[:200])
    stale = CustomerNotification.objects.filter(user=user).order_by("-created_at", "-id").values_list("id", flat=True)[KEEP_LATEST:]
    stale = list(stale)
    if stale:
        CustomerNotification.objects.filter(id__in=stale).delete()
    return note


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
