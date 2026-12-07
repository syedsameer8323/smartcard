"""Delete-my-account: what blocks it, and what is removed or kept.

Removed from the database: the user row and everything that belongs only to them (profile, login history, cart, wishlist,
saved addresses, reviews, support tickets, notifications, chat history; a seller's products, offers and coupons).

Kept, but with every personal detail stripped: orders, return requests and payouts. Sellers' sales and earnings depend on
them, so they move to one inactive placeholder account ("Deleted user").
"""
import logging
from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from .models import DELETED_USER_EMAIL, AuditLog, DeletedAccount, Role, User

logger = logging.getLogger(__name__)

REASONS = {
    "not_using": "I no longer use SmartCart",
    "privacy": "Privacy concerns",
    "alternative": "I found another service",
    "emails": "Too many emails or notifications",
    "other": "Something else",
}
ROLES_THAT_CAN_DELETE = (Role.CUSTOMER, Role.SELLER, Role.DELIVERY)
FINAL_ITEM_STATES = ("delivered", "cancelled")


def mask_email(email):
    local, _, domain = (email or "").partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


def real_users(qs=None):
    """Users without the internal 'Deleted user' placeholder, for counts and admin lists."""
    return (qs if qs is not None else User.objects.all()).exclude(email=DELETED_USER_EMAIL)


def placeholder_user():
    user, created = User.objects.get_or_create(
        email=DELETED_USER_EMAIL,
        defaults={"name": "Deleted user", "role": Role.CUSTOMER, "is_active": False},
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


def deletion_blockers(user):
    """Plain-language reasons this account cannot be deleted right now (empty list = it can)."""
    from adminpanel.finance_views import ledger_queryset, ledger_row
    from delivery.models import ACTIVE_STATUSES, Shipment
    from shop.models import OrderItem, ReturnRequest

    if user.role not in ROLES_THAT_CAN_DELETE or user.is_superuser:
        return ["Admin accounts can't be deleted here. Ask another admin."]
    out = []
    if user.role == Role.CUSTOMER:
        n = OrderItem.objects.filter(order__user=user).exclude(status__in=FINAL_ITEM_STATES).count()
        if n:
            out.append(f"You have {n} order item{'s' if n != 1 else ''} that {'are' if n != 1 else 'is'} still on the way. Wait until {'they are' if n != 1 else 'it is'} delivered or cancel {'them' if n != 1 else 'it'}.")
        r = ReturnRequest.objects.filter(user=user, status__in=ReturnRequest.OPEN_STATES).count()
        if r:
            out.append(f"You have {r} return request{'s' if r != 1 else ''} in progress.")
    elif user.role == Role.SELLER:
        n = OrderItem.objects.filter(seller=user).exclude(status__in=FINAL_ITEM_STATES).count()
        if n:
            out.append(f"You have {n} order item{'s' if n != 1 else ''} to fulfil. Ship or cancel {'them' if n != 1 else 'it'} first.")
        r = ReturnRequest.objects.filter(order_item__seller=user, status__in=ReturnRequest.OPEN_STATES).count()
        if r:
            out.append(f"You have {r} return request{'s' if r != 1 else ''} waiting to be settled.")
        profile = ledger_queryset().filter(user_id=user.pk).first()
        if profile is not None:
            balance = Decimal(ledger_row(profile)["balance"])
            if balance > 0:
                out.append(f"SmartCart still owes you ₹{balance}. Ask the SmartCart team to pay it out, then delete your account.")
    else:
        n = Shipment.objects.filter(partner__user=user, status__in=ACTIVE_STATUSES).count()
        if n:
            out.append(f"You have {n} delivery{'ies' if n != 1 else ''} in progress. Finish {'them' if n != 1 else 'it'} first.")
    return out


def removal_summary(user):
    """What the person is told will happen, by role."""
    base = ["Your profile, sign-in details and activity history", "Saved addresses, notifications and support conversations"]
    if user.role == Role.CUSTOMER:
        return base + ["Your cart, wishlist and product reviews"]
    if user.role == Role.SELLER:
        return base + ["Your store, all your products, offers and coupons"]
    return base + ["Your delivery partner profile"]


def _drop_avatar(url):
    """Best effort: remove the profile photo from Cloudinary. A failure must never undo the deletion."""
    try:
        import cloudinary
        import cloudinary.uploader

        marker = "/upload/"
        if "res.cloudinary.com" not in (url or "") or marker not in url:
            return
        tail = url.split(marker, 1)[1]
        parts = tail.split("/")
        if parts and parts[0].startswith("v") and parts[0][1:].isdigit():
            parts = parts[1:]
        public_id = "/".join(parts).rsplit(".", 1)[0]
        if public_id.startswith("smartcart/avatars/") and cloudinary.config().cloud_name:
            cloudinary.uploader.destroy(public_id, resource_type="image", invalidate=True)
    except Exception:  # noqa: BLE001
        logger.exception("Could not remove the profile photo from Cloudinary")


@transaction.atomic
def delete_account(user, reason="", feedback=""):
    """Delete `user` for good. Raises ValueError (with the reasons) if something still blocks it."""
    from adminpanel.models import SellerPayout
    from catalog.models import Product
    from delivery.models import Shipment
    from shop.models import Order, OrderEmailNotification, Review, ReturnRequest
    from shop.notifications import notify_admins_safely
    from shop.reviews import recompute_product_rating

    user = User.objects.select_for_update().get(pk=user.pk)
    blockers = deletion_blockers(user)
    if blockers:
        raise ValueError(blockers)

    ghost = placeholder_user()
    pk, role, email, joined, avatar = user.pk, user.role, user.email, user.created_at, user.avatar_url
    masked = mask_email(email)

    # 1. Reviews are personal opinions: delete them, then refresh the ratings they counted towards.
    rated = list(Review.objects.filter(user=user).values_list("product_id", flat=True))
    Review.objects.filter(user=user).delete()
    for product_id in set(rated):
        recompute_product_rating(product_id)

    # 2. Orders stay for the sellers' accounting, with the customer's personal details removed.
    order_ids = list(Order.objects.filter(user=user).values_list("id", flat=True))
    OrderEmailNotification.objects.filter(order_id__in=order_ids).delete()
    Shipment.objects.filter(order_id__in=order_ids).update(dest_address="", dest_lat=None, dest_lng=None)
    Order.objects.filter(id__in=order_ids).update(
        user=ghost, shipping_name="Deleted customer", phone="", address="", house_building="", street="", locality="",
        delivery_instructions="", email="", latitude=None, longitude=None)
    ReturnRequest.objects.filter(user=user).update(user=ghost, note="")

    # 3. Payouts to a deleted seller are financial records: keep them, without the seller's identity.
    payout_ids = list(SellerPayout.objects.filter(seller=user).values_list("id", flat=True))
    SellerPayout.objects.filter(seller=user).update(seller=ghost)
    for entry in AuditLog.objects.filter(Q(target_type="User", target_id=str(pk)) | Q(target_type="SellerPayout", target_id__in=[str(i) for i in payout_ids])):
        entry.detail = {k: (masked if k in ("email", "seller") else v) for k, v in (entry.detail or {}).items() if k != "name"}
        entry.save(update_fields=["detail"])

    removed_products = Product.objects.filter(seller=user).count() if role == Role.SELLER else 0
    if role == Role.SELLER:  # their own riders are only useful to them: remove those accounts too
        User.objects.filter(delivery_profile__seller=user).delete()
    DeletedAccount.objects.create(
        role=role, email_masked=masked, joined_at=joined, reason=reason if reason in REASONS else "",
        feedback=(feedback or "").strip()[:300], orders_kept=len(order_ids), products_removed=removed_products)

    # 4. Everything else belonging only to this person goes with the user row (cascade): profile, products, offers,
    #    coupons, cart, wishlist, addresses, notifications, support tickets, chat sessions, login history, tokens.
    user.delete()

    who = {"customer": "A customer", "seller": "A seller", "delivery": "A delivery partner"}.get(role, "An account")
    notify_admins_safely("info", "Account deleted", f"{who} ({masked}) deleted their account.", "/admin")
    transaction.on_commit(lambda: _drop_avatar(avatar))
    return pk
