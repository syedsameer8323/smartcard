"""Returns and replacements: who may ask, and how a request moves from 'requested' to 'completed'.

requested -> approved | rejected   (seller or admin decides)
approved  -> received              (the item is back with the seller)
received  -> completed             (refund sent, or replacement dispatched)
requested -> cancelled             (the customer changes their mind)
"""
import logging
from datetime import timedelta

from django.db import transaction
from shop.dblocks import lock_rows
from django.utils import timezone

from adminpanel.models import PlatformSetting

from .models import OrderItem, ReturnRequest, SellerNotification
from .notifications import notify, notify_admins_safely
from .refund_flow import make_manual_refund, queue_refund
from .refunds import item_net_shares
from .serializers import BusinessError

logger = logging.getLogger(__name__)

# action -> (statuses it can start from, status it moves to)
ACTIONS = {
    "approve": (("requested",), "approved"),
    "reject": (("requested",), "rejected"),
    "received": (("approved",), "received"),
    "complete": (("received",), "completed"),
}
CUSTOMER_MESSAGES = {
    "approved": ("Return approved", "Your {kind} request for {name} was approved. We'll arrange to collect the item from you."),
    "rejected": ("Return not approved", "Your {kind} request for {name} was declined."),
    "received": ("Item received", "The seller received {name}. We're processing your {kind}."),
    "completed": ("Return completed", "Your {kind} for {name} is complete."),
}


def return_window_days():
    return PlatformSetting.load().return_window_days


def return_info(item, window_days, requests):
    """What the customer's UI needs for one order item.

    `requests` is every ReturnRequest of the item (newest first). Returns
    {can_request, blocked_reason, until, request}.
    """
    latest = requests[0] if requests else None
    info = {"can_request": False, "blocked_reason": "", "until": None, "request": None}
    if latest is not None:
        info["request"] = {"id": latest.id, "kind": latest.kind, "status": latest.status, "status_label": latest.get_status_display(),
                           "seller_note": latest.seller_note, "refund_amount": f"{latest.refund_amount:.2f}"}
    if item.status != "delivered" or not item.delivered_at:
        return info
    if window_days <= 0:
        info["blocked_reason"] = "Returns are not available right now."
        return info
    until = item.delivered_at + timedelta(days=window_days)
    info["until"] = until.isoformat()
    if any(r.status in ReturnRequest.OPEN_STATES or r.status == "completed" for r in requests):
        info["blocked_reason"] = "A return is already in progress or completed for this item." if latest and latest.status != "completed" else "This item has already been returned."
    elif timezone.now() > until:
        info["blocked_reason"] = f"The {window_days}-day return window has ended."
    else:
        info["can_request"] = True
    return info


@transaction.atomic
def create_request(user, item_id, kind, reason, note):
    item = lock_rows(OrderItem.objects.select_related("order", "seller")).filter(pk=item_id, order__user=user).first()
    if item is None:
        raise BusinessError("Order item not found.")
    if kind not in ReturnRequest.Kind.values:
        raise BusinessError("Choose return for refund or replacement.")
    if reason not in ReturnRequest.Reason.values:
        raise BusinessError("Please choose a reason.")
    note = str(note or "").strip()[:500]
    if reason == "other" and not note:
        raise BusinessError("Please describe the problem.")
    info = return_info(item, return_window_days(), list(item.returns.all()))
    if not info["can_request"]:
        raise BusinessError(info["blocked_reason"] or "This item can't be returned yet. You can ask once it's delivered.")
    rr = ReturnRequest.objects.create(order_item=item, user=user, kind=kind, reason=reason, note=note)
    if item.seller_id:
        SellerNotification.objects.create(seller_id=item.seller_id, order=item.order, title="Return requested",
                                          message=f"{item.order.code}: customer asked for a {rr.get_kind_display().lower()} of {item.name}.")
    notify(user, "return", "Return requested", f"We sent your request for {item.name} to the seller.", "/returns")
    notify_admins_safely("return", "Return requested", f"{item.order.code}: {rr.get_kind_display().lower()} of {item.name}.", "/admin/returns")
    return rr


@transaction.atomic
def cancel_request(user, pk):
    rr = ReturnRequest.objects.select_for_update().filter(pk=pk, user=user).first()
    if rr is None:
        raise BusinessError("Request not found.")
    if rr.status != "requested":
        raise BusinessError("Only a request that hasn't been decided yet can be cancelled.")
    rr.status = "cancelled"
    rr.save(update_fields=["status", "updated_at"])
    return rr


@transaction.atomic
def apply_action(rr_id, action, note="", *, seller=None):
    """Move a request forward. `seller` limits the request to that seller's items (None = admin)."""
    if action not in ACTIONS:
        raise BusinessError("Unknown action.")
    rr = lock_rows(ReturnRequest.objects.select_related("order_item__order", "user")).filter(pk=rr_id).first()
    if rr is None or (seller is not None and rr.order_item.seller_id != seller.id):
        raise BusinessError("Request not found.")
    allowed, new_status = ACTIONS[action]
    if rr.status not in allowed:
        raise BusinessError(f"This request is '{rr.get_status_display().lower()}', so you can't {action} it now.")
    note = str(note or "").strip()[:500]
    if action == "reject" and not note:
        raise BusinessError("Please tell the customer why it was declined.")
    if action == "received":
        from delivery.reverse import blocks_receipt
        why = blocks_receipt(rr)
        if why:
            raise BusinessError(why)

    item = rr.order_item
    if action == "complete" and rr.kind == "refund":
        order = item.order
        amount = item_net_shares(order).get(item.id, 0)
        rr.refund_amount = amount
        if order.payment_status == "paid" and amount > 0:
            rr.refund_reference = "queued"
            rr.status = new_status
            rr.save()
            queue_refund(order, amount, kind="return", items=[item], return_request=rr)
        else:  # cash on delivery: SmartCart holds the cash, so SmartCart sends it back by UPI or bank transfer
            rr.refund_reference = "manual"
            if amount > 0 and order.payment_method == "cod":
                rr.status = new_status
                rr.save()
                make_manual_refund(order, amount, item=item, return_request=rr)
    rr.status = new_status
    if note:
        rr.seller_note = note
    rr.save()
    title, text = CUSTOMER_MESSAGES[new_status]
    kind_label = "return" if rr.kind == "refund" else "replacement"
    message = text.format(kind=kind_label, name=item.name)
    if new_status == "completed" and rr.kind == "refund":
        if rr.refund_reference != "manual":
            message += " Your refund is being reviewed and will go to your original payment method."
        elif rr.payout_details:
            message += f" SmartCart will send your ₹{rr.refund_amount} refund to the account you gave, usually within 3 working days."
        else:
            message += f" Add your UPI ID or bank details under Returns so SmartCart can send your ₹{rr.refund_amount} refund."
    notify(rr.user, "return", title, message, "/returns")
    if action == "approve":
        # Reverse logistics: someone has to collect the item from the customer and bring it back to the seller.
        from delivery.reverse import create_pickup
        create_pickup(rr)
    return rr
