"""Remember-this-device for delivery partners (riders sign in all day; an emailed code every time is a poor fit)."""
import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone

from .activity import _device
from .models import Role, TrustedDevice

MAX_DEVICES = 5


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue_device_token(user, request):
    """Create a trusted device for a delivery partner and return the secret token (shown once)."""
    if user.role != Role.DELIVERY:
        return None
    token = secrets.token_urlsafe(32)
    TrustedDevice.objects.create(user=user, token_hash=_hash(token), label=_device(request)[:160],
                                 expires_at=timezone.now() + timedelta(days=TrustedDevice.LIFETIME_DAYS))
    stale = list(TrustedDevice.objects.filter(user=user).values_list("id", flat=True)[MAX_DEVICES:])
    TrustedDevice.objects.filter(id__in=stale).delete()
    return token


def valid_device(user, token):
    """True (and the device is touched) when `token` is a live trusted device of this delivery partner."""
    if user.role != Role.DELIVERY or not token or not isinstance(token, str):
        return False
    device = TrustedDevice.objects.filter(user=user, token_hash=_hash(token), expires_at__gt=timezone.now()).first()
    if device is None:
        return False
    device.last_used_at = timezone.now()
    device.save(update_fields=["last_used_at"])
    return True


def forget_devices(user):
    TrustedDevice.objects.filter(user=user).delete()
