"""Emails about courier shipments."""
import logging

from config.mailer import run_in_background, send_email

from .models import Shipment

logger = logging.getLogger(__name__)


def send_courier_shipped_email(shipment_id):
    """Tell the customer their parcel went with a courier: who, tracking ID and link, expected date, what's inside and where to."""
    return run_in_background(_send, shipment_id)


def _send(shipment_id):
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
        items = [(i.name, i.quantity, "") for i in s.items.all() if i.status != "cancelled"] or [("Your items", 1, "")]
        expected = s.expected_delivery.strftime("%A, %d %B %Y") if s.expected_delivery else "Not provided by the seller yet"
        details = [("Order ID", order.code), ("Courier", s.courier_name), ("Tracking ID", s.tracking_number), ("Expected delivery", expected),
                   ("Shipped from", store), ("Delivering to", s.dest_address)]
        send_email(
            recipient, f"Your order {order.code} is on its way with {s.courier_name}", sync=True,
            heading="Your parcel is with the courier", name=(order.shipping_name or "").split(" ")[0], badge="Shipped", tone="info",
            paragraphs=[f"Good news! {store} has handed your order to a courier."], details=details,
            items=[(n, q, "") for n, q, _ in items], items_title="Items in this shipment",
            note="When your parcel arrives, please open your order on SmartCart and confirm that you received it. If it doesn't arrive, tell us there too and we'll look into it.",
            button=("Track my parcel", s.tracking_url or f"/orders/{order.pk}/track"),
            footer_reason="You are receiving this email because of an update to your SmartCart order.")
        return True
    except Exception:  # noqa: BLE001 - an email problem must never undo shipping
        logger.exception("Could not send the courier email for shipment %s", shipment_id)
        return False
