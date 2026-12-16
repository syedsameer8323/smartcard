"""Which in-app notifications are ALSO sent by email, and how they look.

Every in-app notice goes through shop.notifications.notify(). When its title appears in RULES below, the same
message is emailed (branded HTML + plain text) to that person after the surrounding database transaction commits.

Not listed on purpose (so nobody gets two emails or a flood):
  * order placed / confirmed / shipped / out for delivery / delivered / cancelled, payment confirmed, courier tracking,
    back in stock, seller approval: they already have their own detailed emails (shop/email_notifications.py ...).
  * small progress updates such as "Pickup being arranged" or "Return on its way".

To email another notification, add its exact title to RULES. A rule may limit it to some roles.
"""
import logging

from django.db import transaction

from config.mailer import send_email

logger = logging.getLogger(__name__)

ALL = ("customer", "seller", "delivery", "admin")


def R(badge, tone="info", button="Open SmartCart", roles=ALL, note="", note_tone="info", heading=""):
    return {"badge": badge, "tone": tone, "button": button, "roles": roles, "note": note, "note_tone": note_tone, "heading": heading}


RULES = {
    # ---- refunds and returns (customer)
    "Where should we send your refund?": R("Action needed", "action", "Add refund details", note="We can't send your money until you add your UPI ID or bank details under Returns.", note_tone="action"),
    "We still need your refund details": R("Action needed", "action", "Add refund details", note="Your refund is on hold until we have your UPI ID or bank details.", note_tone="action"),
    "Your refund was approved": R("Refund", "success", "View my orders", note="Refunds usually reach your account within 5-7 business days after they are sent.", note_tone="success"),
    "Your refund has been sent": R("Refund", "success", "View my returns"),
    "Your refund is delayed": R("Refund", "warning", "View my orders", note="Nothing is lost. Our team is looking into it and will complete your refund.", note_tone="warning"),
    "Payment will be refunded": R("Refund", "info", "View my orders"),
    "Return approved": R("Return", "success", "View my returns"),
    "Return not approved": R("Return", "warning", "View my returns"),
    "Return completed": R("Return", "success", "View my returns"),
    "A rider will collect your return": R("Return pickup", "info", "View my returns", note="Keep the item packed and have your pickup code ready. You can find it under Returns.", note_tone="info"),
    "A courier will collect your return": R("Return pickup", "info", "View my returns"),
    "We couldn't collect your return": R("Return pickup", "warning", "View my returns"),
    "We'll try to collect again": R("Return pickup", "info", "View my returns"),
    "Your return was closed": R("Return", "warning", "Contact support"),
    # ---- delivery problems (customer)
    "Did you receive your order?": R("Action needed", "action", "Confirm my order"),
    "We're following up on your parcel": R("Order update", "info", "Track my order"),
    "We couldn't deliver your order": R("Delivery", "warning", "View my orders"),
    "We'll deliver again": R("Delivery", "info", "View my orders"),
    "Your order is going back to the seller": R("Delivery", "warning", "View my orders"),
    "Support replied to your request": R("Support", "info", "View the reply"),
    # ---- seller
    "Return requested": R("Return request", "action", "Review the return", roles=("seller",)),
    "Returned item arrived": R("Return", "action", "Confirm item received", roles=("seller",)),
    "Parcel coming back": R("Delivery", "action", "Open my orders", roles=("seller",)),
    "Customer disputed a courier delivery": R("Delivery dispute", "warning", "View deliveries", roles=("seller",)),
    "Courier delivery claim rejected": R("Delivery", "info", "View deliveries", roles=("seller",)),
    "A product was hidden by SmartCart": R("Product", "warning", "Open my products", roles=("seller",)),
    "A product is visible again": R("Product", "success", "Open my products", roles=("seller",)),
    # ---- seller and delivery partner
    "Payout recorded": R("Payout", "success", "View earnings", roles=("seller", "delivery")),
    # ---- delivery partner
    "New delivery assigned": R("New job", "action", "Open the app", roles=("delivery",)),
    "Return pickup assigned": R("New job", "action", "Open the app", roles=("delivery",)),
    "Delivery to retry": R("Delivery", "action", "Open the app", roles=("delivery",)),
    "Return pickup to retry": R("Return pickup", "action", "Open the app", roles=("delivery",)),
    "Your delivery partner application was approved": R("Application", "success", "Open the app", roles=("delivery",)),
    "Your delivery partner application was not approved": R("Application", "warning", "Open SmartCart", roles=("delivery",)),
    # ---- admin (only when "Email admins" is on)
    "New seller application": R("Needs review", "action", "Review applications", roles=("admin",)),
    "New delivery partner application": R("Needs review", "action", "Review applications", roles=("admin",)),
    "Online refund to approve": R("Needs approval", "action", "Approve refunds", roles=("admin",)),
    "COD refund to pay": R("Needs payment", "action", "Open payments", roles=("admin",)),
    "Refund needs attention": R("Refund failed", "danger", "Open payments", roles=("admin",)),
    "Payment amount mismatch": R("Payment check", "danger", "Open payments", roles=("admin",)),
    "Late payment refunded automatically": R("Payment", "info", "Open payments", roles=("admin",)),
    "New support request": R("Support", "action", "Open the request", roles=("admin",)),
    "Courier delivery disputed": R("Delivery dispute", "warning", "Open deliveries", roles=("admin",)),
    "Delivery failed": R("Delivery", "warning", "Open deliveries", roles=("admin",)),
    "Return pickup failed": R("Return pickup", "warning", "Open return pickups", roles=("admin",)),
    "Return pickup to arrange": R("Needs action", "action", "Arrange the pickup", roles=("admin",)),
    "Book a courier": R("Needs action", "action", "Open deliveries", roles=("admin",)),
    "Book a courier for a return": R("Needs action", "action", "Open return pickups", roles=("admin",)),
}

FOOTERS = {
    "customer": "You are receiving this email because of an update to your SmartCart order or account.",
    "seller": "You are receiving this email because you sell on SmartCart.",
    "delivery": "You are receiving this email because you are a SmartCart delivery partner.",
    "admin": "You are receiving this email because you are a SmartCart administrator.",
}


def _first_name(user):
    return (getattr(user, "name", "") or "").strip().split(" ")[0]


def email_for_notification(user, title, message="", link="", force=False):
    """Queue the email for one in-app notification. Does nothing for titles without a rule. Never raises."""
    try:
        rule = RULES.get(title)
        role = getattr(user, "role", "")
        if (rule is None and not force) or not getattr(user, "email", "") or not getattr(user, "is_active", True):
            return False
        if rule is None:
            rule = R("Update")
        if role not in rule["roles"]:
            return False
        from adminpanel.models import PlatformSetting
        setting = PlatformSetting.load()
        if not setting.email_notifications_enabled or (role == "admin" and not setting.email_admin_alerts):
            return False
        content = dict(
            heading=rule["heading"] or title, name=_first_name(user), paragraphs=[message], badge=rule["badge"], tone=rule["tone"],
            button=(rule["button"], link) if link else None, note=rule["note"], note_tone=rule["note_tone"],
            footer_reason=FOOTERS.get(role, ""), signoff="Thank you for being part of SmartCart.")
        to, subject = user.email, f"{title} - SmartCart"
        transaction.on_commit(lambda: send_email(to, subject, sync=False, **content))
        return True
    except Exception:  # noqa: BLE001 - an email problem must never undo the action that caused the notification
        logger.exception("Could not queue the email for notification %r", title)
        return False
