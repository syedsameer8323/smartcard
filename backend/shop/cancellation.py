"""Cancellation rules and the shared 'cancel these items' routine used by customers and sellers."""
import logging
from datetime import timedelta
from decimal import Decimal

from django.db.models import F
from django.utils import timezone

from catalog.models import Product, ProductVariant

from .models import Coupon
from .refund_flow import queue_refund
from .refunds import item_net_shares

logger = logging.getLogger(__name__)

CUSTOMER_REASONS = {
    "changed_mind": "I changed my mind",
    "ordered_by_mistake": "Ordered by mistake",
    "better_price": "Found a better price elsewhere",
    "delivery_too_slow": "Delivery is taking too long",
    "wrong_details": "Wrong address or product details",
    "other": "Other reason",
}
SELLER_REASONS = {
    "out_of_stock": "Item is out of stock",
    "cannot_deliver": "Unable to deliver to this address",
    "pricing_error": "Pricing or listing error",
    "other": "Other reason",
}

# A customer can cancel until the seller starts preparing the order.
CUSTOMER_CANCELLABLE = ("pending", "confirmed")
# An online payment that was never completed is treated as abandoned after this long.
ABANDONED_PAYMENT_AFTER = timedelta(minutes=5)
# ...and an online order still unpaid after this long is cancelled automatically (stock and coupon given back).
ABANDONED_ORDER_EXPIRY = timedelta(minutes=5)
# A UPI QR link cannot expire sooner than about 15 minutes (a Razorpay rule), so QR orders get longer before being cancelled.
QR_ORDER_EXPIRY = timedelta(minutes=20)


def expiry_for(order):
    """How long an unpaid online order may wait for its payment before it is cancelled automatically."""
    return QR_ORDER_EXPIRY if order.payment_method == "upi_qr" else ABANDONED_ORDER_EXPIRY


def customer_cancel_block(order, items):
    """Return why a customer cannot cancel this order right now, or None if they can."""
    active = [i for i in items if i.status != "cancelled"]
    if not active:
        return "This order has already been cancelled."
    if any(i.status not in CUSTOMER_CANCELLABLE for i in active):
        return "This order is already being prepared or shipped, so it can no longer be cancelled."
    if order.payment_method == "razorpay" and order.payment_status == "pending" and order.razorpay_order_id:
        if timezone.now() - order.created_at < ABANDONED_PAYMENT_AFTER:
            return "Your payment is still being processed. Please try again in a few minutes."
    return None


def release_coupon(order):
    """Give the coupon use back when an order is cancelled completely."""
    if not order.coupon_code:
        return
    coupon = Coupon.objects.select_for_update().filter(code=order.coupon_code).first()
    if coupon:
        if order.coupon_reserved and coupon.reserved_count > 0:
            coupon.reserved_count -= 1
        elif not order.coupon_reserved and coupon.usage_count > 0:
            coupon.usage_count -= 1
        coupon.save(update_fields=["reserved_count", "usage_count"])
    if order.coupon_reserved:
        order.coupon_reserved = False
        order.save(update_fields=["coupon_reserved"])


def cancel_items(order, all_items, to_cancel, *, by, reason, note=""):
    """Cancel `to_cancel` (a subset of `all_items`): restore stock, refund paid money, free the coupon.

    Must run inside a transaction. The refund is saved as a queued Refund in the SAME transaction and sent to the
    gateway right after it commits (and retried until it works), so a gateway outage can delay a refund but never
    leaves an order cancelled-without-refund or refunded-without-cancel. Returns the total amount to be refunded.
    """
    from .stock_alerts import schedule_back_in_stock

    now = timezone.now()
    paid = order.payment_status == "paid"
    shares = item_net_shares(order, all_items) if paid else {}
    refund_total = Decimal("0.00")
    restocked = set()  # products that were sold out and now have stock again

    # Stock is given back in a fixed (product id) order, so two cancellations can never wait on each other.
    for item in sorted(to_cancel, key=lambda i: (i.product_id or 0, i.variant_id or 0, i.id)):
        # An item that had an option whose option row was since deleted must not inflate the product total.
        if item.product_id and (not item.variant_label or item.variant_id):
            if not Product.objects.filter(pk=item.product_id, stock__gt=0).exists():
                restocked.add(item.product_id)
            Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)
            if item.variant_id:
                ProductVariant.objects.filter(pk=item.variant_id).update(stock=F("stock") + item.quantity)
        item.status = "cancelled"
        item.cancelled_at = now
        item.cancelled_by = by
        item.cancel_reason = reason[:80]
        item.cancel_note = note[:300]
        if paid:
            item.refund_amount = shares.get(item.id, Decimal("0.00"))
            refund_total += item.refund_amount

    everything_cancelled = all(i.status == "cancelled" for i in all_items)
    if everything_cancelled:
        release_coupon(order)
        # Shipping was charged once on the whole order, so it is refunded once, with the last cancellation.
        if paid and order.shipping_fee and to_cancel:
            to_cancel[-1].refund_amount += order.shipping_fee
            refund_total += order.shipping_fee

    if paid and refund_total > 0:
        for item in to_cancel:
            item.refund_reference = "queued"
    for item in to_cancel:
        item.save(update_fields=["status", "status_updated_at", "cancelled_at", "cancelled_by", "cancel_reason",
                                 "cancel_note", "refund_amount", "refund_reference"])
    if paid and refund_total > 0:
        queue_refund(order, refund_total, kind="cancellation", items=to_cancel)
    for product_id in restocked:
        schedule_back_in_stock(product_id)
    return refund_total
