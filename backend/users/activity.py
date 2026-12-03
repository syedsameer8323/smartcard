"""A person's own activity history (shown on their Activity page).

record_activity() never raises: a problem while writing history must never break a login, an order or a payment.
"""
import logging

from .audit import client_ip
from .models import UserActivity

logger = logging.getLogger(__name__)

KEEP_LATEST = 500  # per person; older rows are pruned when new ones arrive


def _device(request):
    """A short, readable device hint from the User-Agent header, e.g. 'Chrome on Windows'."""
    ua = (request.META.get("HTTP_USER_AGENT", "") if request is not None else "") or ""
    if not ua:
        return ""
    low = ua.lower()
    browser = next((name for key, name in (("edg", "Edge"), ("opr", "Opera"), ("chrome", "Chrome"), ("firefox", "Firefox"), ("safari", "Safari")) if key in low), "Browser")
    system = next((name for key, name in (("android", "Android"), ("iphone", "iPhone"), ("ipad", "iPad"), ("windows", "Windows"), ("mac os", "macOS"), ("linux", "Linux")) if key in low), "")
    return f"{browser} on {system}" if system else browser


def record_activity(user, kind, action, description, request=None):
    """Add one line to `user`'s history. `kind` is a UserActivity.Kind value."""
    if user is None or not getattr(user, "pk", None):
        return None
    try:
        row = UserActivity.objects.create(
            user=user, kind=kind, action=action[:40], description=description[:200],
            ip_address=client_ip(request), device=_device(request)[:160],
        )
        stale = list(UserActivity.objects.filter(user=user).order_by("-created_at", "-id").values_list("id", flat=True)[KEEP_LATEST:])
        if stale:
            UserActivity.objects.filter(id__in=stale).delete()
        return row
    except Exception:  # noqa: BLE001 - history is best effort
        logger.exception("Could not record activity %s for user %s", action, getattr(user, "pk", None))
        return None
