"""Emails about courier shipments."""
import logging

from django.conf import settings
from django.core.mail import send_mail

from .models import Shipment

logger = logging.getLogger(__name__)


def send_courier_shipped_email(shipment_id):
    """Tell the customer their parcel went with a courier: who, tracking ID and link, expected date, what's inside and where to."""
    try:
        s = Shipment.objects.select_related("order", "order__user", "seller").prefetch_related("items").filter(pk=shipment_id).first()
        if s is None or not s.courier_name:
            return False
        order = s.order
        recipient = order.email or getattr(order.user, "email", "")
        if not recipient:
            logger.warning("No recipient email for courier shipment %s", shipment_id)
            return False
        store = getattr(getattr(s.seller, "seller_profile", None), "store_name", "") or getattr(s.seller, "name", "the seller")
        items = "\n".join(f"- {i.name} x {i.quantity}" for i in s.items.all() if i.status != "cancelled") or "- Your items"
        expected = s.expected_delivery.strftime("%A, %d %B %Y") if s.expected_delivery else "Not provided by the seller yet"
        body = f"""
Hello {order.shipping_name or ''},

Good news! {store} has handed your order to a courier.

Order ID: {order.code}
Courier: {s.courier_name}
Tracking ID: {s.tracking_number}
Track your parcel: {s.tracking_url or 'Open the tracking page on SmartCart for the latest details.'}
Expected delivery: {expected}
Shipped from: {store}
Delivering to: {s.dest_address}

Items in this shipment:
{items}

When your parcel arrives, please open your order on SmartCart and confirm that you received it. If it doesn't arrive, tell us there too and we'll look into it.

Thank you for shopping with SmartCart!

The SmartCart Team
""".strip()
        send_mail(subject=f"Your order {order.code} is on its way with {s.courier_name}", message=body,
                  from_email=settings.DEFAULT_FROM_EMAIL, recipient_list=[recipient], fail_silently=False)
        return True
    except Exception:  # noqa: BLE001 - an email problem must never undo shipping
        logger.exception("Could not send the courier email for shipment %s", shipment_id)
        return False
