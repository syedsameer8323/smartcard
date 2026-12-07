"""One home for order-item status rules, shared by seller, admin and delivery code.

Before this module the transition table, timestamp fields and COD-collection rule were
copied into the seller views and the admin views. Anything that moves an OrderItem
between statuses should go through here so the rules cannot drift apart.
"""
from django.utils import timezone

from .email_notifications import schedule_order_notification
from .notifications import notify

# Allowed manual moves for a seller. Delivery partners drive the last two steps
# (shipped -> out_for_delivery -> delivered) through the delivery app.
FLOW = {
    "pending": ["confirmed", "cancelled"],
    "confirmed": ["processing", "cancelled"],
    "processing": ["shipped", "cancelled"],
    "shipped": ["out_for_delivery"],
    "out_for_delivery": ["delivered"],
    "delivered": [],
    "cancelled": [],
}

TIMESTAMP_FIELDS = {
    "confirmed": "confirmed_at",
    "processing": "processing_at",
    "shipped": "shipped_at",
    "out_for_delivery": "out_for_delivery_at",
    "delivered": "delivered_at",
}

EMAIL_EVENTS = {
    "confirmed": "order_confirmed",
    "shipped": "order_shipped",
    "out_for_delivery": "out_for_delivery",
    "delivered": "order_delivered",
    "cancelled": "order_cancelled",
}

# In-app wording for each order-level status change.
APP_MESSAGES = {
    "confirmed": ("Order confirmed", "Your order {code} was confirmed by the seller."),
    "shipped": ("Order packed", "Your order {code} is packed and ready. SmartCart is arranging pickup and delivery."),
    "out_for_delivery": ("Out for delivery", "Your order {code} is out for delivery. Track it on the map."),
    "delivered": ("Order delivered", "Your order {code} was delivered. How was it? You can rate the items."),
    "cancelled": ("Order cancelled", "Your order {code} was cancelled."),
}

STATUS_PRIORITY = ["pending", "confirmed", "processing", "shipped", "out_for_delivery", "delivered"]


def overall_status(statuses):
    """Customer-facing status from item statuses: the least advanced active item wins."""
    statuses = set(statuses)
    if not statuses:
        return "pending"
    statuses.discard("cancelled")
    if not statuses:
        return "cancelled"
    for current in STATUS_PRIORITY:
        if current in statuses:
            return current
    return "pending"


def get_order_status(order):
    return overall_status(order.items.values_list("status", flat=True))


def collect_cod_if_complete(order):
    """Cash is collected once every active item of a COD order is delivered.

    "cod_collected" (not "paid") keeps the online-refund logic from treating cash as a card payment.
    """
    if (
        order.payment_method == "cod"
        and order.payment_status == "cod_pending"
        and not order.items.exclude(status__in=("delivered", "cancelled")).exists()
    ):
        order.payment_status = "cod_collected"
        order.save(update_fields=["payment_status"])
        return True
    return False


def set_item_status(item, new_status, *, now=None):
    """Write a new status plus its timeline timestamp onto one item (no side effects)."""
    item.status = new_status
    fields = ["status", "status_updated_at"]
    stamp = TIMESTAMP_FIELDS.get(new_status)
    if stamp:
        setattr(item, stamp, now or timezone.now())
        fields.append(stamp)
    item.save(update_fields=fields)


def notify_customer_if_status_changed(order, old_status):
    new_status = get_order_status(order)
    if new_status != old_status:
        text = APP_MESSAGES.get(new_status)
        if text:
            notify(order.user, "order", text[0], text[1].format(code=order.code), "/orders")
        event = EMAIL_EVENTS.get(new_status)
        if event:
            schedule_order_notification(
                order=order,
                recipient=order.email or getattr(order.user, "email", ""),
                event=event,
            )
    return new_status


def move_items(order, items, new_status):
    """Move several items together (a delivery partner delivering one shipment).

    Must run inside a transaction with `order` already locked. Handles COD collection and
    tells the customer when the order-level status changes.
    """
    old_status = get_order_status(order)
    now = timezone.now()
    for item in items:
        if item.status != new_status:
            set_item_status(item, new_status, now=now)
    if new_status == "delivered":
        collect_cod_if_complete(order)
    return notify_customer_if_status_changed(order, old_status)
