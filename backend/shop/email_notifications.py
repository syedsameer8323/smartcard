"""Order emails: placed, paid, confirmed, shipped, out for delivery, delivered, cancelled (customer) and new / cancelled order (seller).

Each email is sent at most once per order, event and recipient (OrderEmailNotification). They use the shared branded
layout in config/mailer.py.
"""
import logging

from django.db import IntegrityError, transaction

from config.mailer import money, run_in_background, send_email

from .models import OrderEmailNotification

logger = logging.getLogger(__name__)

# event: (subject, heading, intro, badge, tone, button label, where the button goes: customer / seller)
EVENT_DETAILS = {
    "order_placed": ("Your SmartCart order has been placed", "Thank you, we have your order", "We have received your order and will keep you posted at every step.", "Order placed", "success", "View my order"),
    "payment_successful": ("SmartCart payment successful", "Payment received", "Your payment has been verified successfully.", "Payment", "success", "View my order"),
    "order_confirmed": ("Your SmartCart order is confirmed", "Your order is confirmed", "The seller has confirmed your order and is getting it ready.", "Order update", "success", "Track my order"),
    "order_shipped": ("Your SmartCart order has been shipped", "Your order is packed and on its way", "Your order has been shipped and is on its way.", "Order update", "info", "Track my order"),
    "out_for_delivery": ("Your SmartCart order is out for delivery", "Out for delivery today", "Your order is on its way to your delivery address. Please keep your phone nearby.", "Out for delivery", "action", "Track my order"),
    "order_delivered": ("Your SmartCart order has been delivered", "Your order has been delivered", "Your order has been marked as delivered. We hope you love it! You can rate your items from your orders page.", "Delivered", "success", "Rate my items"),
    "order_cancelled": ("Your SmartCart order has been cancelled", "Your order was cancelled", "Your order or order item has been cancelled.", "Cancelled", "warning", "View my orders"),
    "seller_new_order": ("New order received - SmartCart", "You have a new order", "A new customer order has been received. Please review it in your seller dashboard.", "New order", "action", "Open my orders"),
    "seller_order_cancelled": ("Order cancelled - SmartCart", "An order was cancelled", "A customer has cancelled an order containing your product. Please review your seller dashboard.", "Cancelled", "warning", "Open my orders"),
}

PAYMENT_LABELS = {
    "paid": "Paid", "pending": "Awaiting payment", "cod_pending": "Pay on delivery", "cod_paid": "Paid in cash on delivery",
    "failed": "Payment failed", "refunded": "Refunded", "partially_refunded": "Partly refunded",
}


def _payment_label(value):
    return PAYMENT_LABELS.get(value, str(value or "").replace("_", " ").capitalize())


def _is_customer(order, recipient):
    mine = {(order.email or "").lower(), (getattr(order.user, "email", "") or "").lower()}
    return recipient.lower() in mine


def build_order_email(order, recipient, event):
    """Everything the email shows, as keyword arguments for config.mailer.send_email."""
    subject, heading, intro, badge, tone, button_label = EVENT_DETAILS[event]
    customer = _is_customer(order, recipient)
    items = list(order.items.select_related("seller"))
    if not customer:   # a seller only sees their own products
        own = [i for i in items if i.seller_id and (i.seller.email or "").lower() == recipient.lower()]
        items = own or items
    shown = [(i.name, i.quantity, money(i.price * i.quantity)) for i in items]

    paragraphs = [intro]
    note, note_tone = "", "info"
    if event in ("order_cancelled", "seller_order_cancelled"):
        cancelled = [i for i in items if i.status == "cancelled"]
        if cancelled and cancelled[-1].cancel_reason:
            paragraphs.append(f"Reason: {cancelled[-1].cancel_reason}")
        refunded = sum((i.refund_amount for i in items), 0)
        if refunded and event == "order_cancelled":
            note, note_tone = f"A refund of {money(refunded)} will go back to your original payment method once SmartCart approves it. It usually reaches your account in 5-7 business days.", "success"

    details = [("Order ID", order.code)]
    if customer:
        details.append(("Payment", _payment_label(order.payment_status)))
        if order.shipping_name:
            details.append(("Delivering to", order.shipping_name))
    totals = []
    if customer:
        totals = [("Subtotal", money(order.subtotal), False)]
        if order.discount_amount:
            totals.append(("Discount", "-" + money(order.discount_amount), False))
        totals += [("Shipping", money(order.shipping_fee), False), ("Total", money(order.total), True)]
    else:
        totals = [("Your items", money(sum(i.price * i.quantity for i in items)), True)]

    if customer:
        path = f"/orders/{order.pk}/track" if event in ("order_shipped", "out_for_delivery") else "/orders"
        name = (order.shipping_name or getattr(order.user, "name", "") or "").split(" ")[0]
        footer = "You are receiving this email because of an update to your SmartCart order."
    else:
        path, name = "/seller/orders", ""
        footer = "You are receiving this email because you sell on SmartCart."
    return {
        "subject": f"{subject} - {order.code}",
        "content": dict(heading=heading, name=name, paragraphs=paragraphs, badge=badge, tone=tone, details=details, items=shown,
                        items_title="Items in this order", totals=totals, note=note, note_tone=note_tone, button=(button_label, path),
                        footer_reason=footer, preheader=f"{heading} ({order.code})"),
    }


def send_order_notification(order, recipient, event):
    """
    Send one order notification.

    The database record is created only after Django reports that the email was sent successfully. A unique
    constraint prevents two successful attempts from creating duplicate notification records.
    """
    if not recipient:
        logger.warning("Skipping order email: recipient is missing. Order ID=%s", order.pk)
        return False
    if event not in EVENT_DETAILS:
        logger.error("Unknown order email event: %s", event)
        return False

    try:
        with transaction.atomic():
            if OrderEmailNotification.objects.filter(order=order, event=event, recipient_email=recipient).exists():
                return True
            built = build_order_email(order, recipient, event)
            if not send_email(recipient, built["subject"], sync=True, **built["content"]):
                return False
            try:
                OrderEmailNotification.objects.create(order=order, event=event, recipient_email=recipient)
            except IntegrityError:
                # Another request recorded this notification first.
                return OrderEmailNotification.objects.filter(order=order, event=event, recipient_email=recipient).exists()
            return True
    except Exception:
        logger.exception("Failed to send order email. Order ID=%s, event=%s", order.pk, event)
        return False


def schedule_order_notification(order, recipient, event):
    """
    Schedule an email after the current database transaction commits (and off the request, so the page stays fast).
    Email failures must not undo the order or payment operation.
    """
    if not recipient:
        logger.warning("No recipient email for order %s, event %s", order.pk, event)
        return

    order_id = order.pk

    def send_after_commit():
        try:
            from .models import Order

            send_order_notification(order=Order.objects.get(pk=order_id), recipient=recipient, event=event)
        except Exception:
            logger.exception("Could not process email for order %s, event %s", order_id, event)

    transaction.on_commit(lambda: run_in_background(send_after_commit))
