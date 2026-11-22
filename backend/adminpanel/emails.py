import logging

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)

MESSAGES = {
    "approved": ("Your SmartCart seller account is approved", "Good news! Your store is approved. Your products are now visible to customers."),
    "rejected": ("Your SmartCart seller application", "We couldn't approve your seller application."),
    "suspended": ("Your SmartCart seller account is suspended", "Your seller account has been suspended and your products are hidden from customers."),
}


def notify_seller_status(profile):
    """Email a seller about a status change. Never raises: an email problem must not undo the decision."""
    message = MESSAGES.get(profile.status)
    if not message or not profile.user.email:
        return
    subject, body = message
    if profile.status_reason:
        body += f"\n\nReason: {profile.status_reason}"
    body += "\n\nIf you have questions, reply to this email or open a support ticket from your seller workspace.\n\n- SmartCart"
    try:
        send_mail(subject, body, getattr(settings, "DEFAULT_FROM_EMAIL", None), [profile.user.email], fail_silently=False)
    except Exception:  # noqa: BLE001
        logger.exception("Could not email seller %s about status %s", profile.user_id, profile.status)
