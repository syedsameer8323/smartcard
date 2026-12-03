"""Mirror every seller notification into the unified notification inbox (the bell), without touching the 6+ places that create them."""
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import SellerNotification
from .notifications import notify_safely


@receiver(post_save, sender=SellerNotification, dispatch_uid="mirror_seller_notification")
def mirror_seller_notification(sender, instance, created, **kwargs):
    if not created or not instance.seller_id:
        return
    kind = "stock" if "stock" in instance.title.lower() else "return" if "return" in instance.title.lower() else "order"
    link = "/seller/returns" if kind == "return" else "/seller/products" if kind == "stock" else "/seller/orders"
    notify_safely(instance.seller, kind, instance.title, instance.message, link)
