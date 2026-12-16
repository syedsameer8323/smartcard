import logging

from config.mailer import send_email

logger = logging.getLogger(__name__)

# status: (subject, heading, sentence, badge, tone, button label)
MESSAGES = {
    "approved": ("Your SmartCart seller account is approved", "Your store is approved", "Good news! Your store is approved. Your products are now visible to customers.", "Approved", "success", "Open my seller workspace"),
    "rejected": ("Your SmartCart seller application", "About your seller application", "We couldn't approve your seller application.", "Not approved", "warning", "Open SmartCart"),
    "suspended": ("Your SmartCart seller account is suspended", "Your seller account is suspended", "Your seller account has been suspended and your products are hidden from customers.", "Suspended", "danger", "Open SmartCart"),
}


def notify_seller_status(profile):
    """Email a seller about a status change. Never raises: an email problem must not undo the decision."""
    message = MESSAGES.get(profile.status)
    if not message or not profile.user.email:
        return
    subject, heading, sentence, badge, tone, button = message
    paragraphs = [sentence]
    if profile.status_reason:
        paragraphs.append(f"Reason: {profile.status_reason}")
    paragraphs.append("If you have questions, open a support ticket from your seller workspace.")
    try:
        send_email(profile.user.email, subject, sync=True, heading=heading, name=(profile.user.name or "").split(" ")[0], paragraphs=paragraphs,
                   badge=badge, tone=tone, button=(button, "/seller"), footer_reason="You are receiving this email because you applied to sell on SmartCart.")
    except Exception:  # noqa: BLE001
        logger.exception("Could not email seller %s about status %s", profile.user_id, profile.status)
