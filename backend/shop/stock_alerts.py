"""'Notify me when back in stock' for customers."""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from users.permissions import IsCustomer

from .models import StockAlert
from .notifications import notify
from .serializers import BusinessError

logger = logging.getLogger(__name__)


def notify_back_in_stock(product_id):
    """Tell everyone waiting for this product that it can be bought again (in-app + email)."""
    product = Product.objects.filter(pk=product_id).first()
    if product is None or product.stock < 1:
        return 0
    alerts = list(StockAlert.objects.filter(product=product, notified_at__isnull=True).select_related("user"))
    for alert in alerts:
        notify(alert.user, "stock", "Back in stock", f"{product.name} is available again.", f"/product/{product.id}")
        if alert.user.email:
            frontend = getattr(settings, "FRONTEND_URL", "").rstrip("/")
            try:
                send_mail(f"{product.name} is back in stock",
                          f"Good news! {product.name} is available again on SmartCart.\n\n{frontend}/product/{product.id}\n\nStock is limited, so order soon.",
                          getattr(settings, "DEFAULT_FROM_EMAIL", None), [alert.user.email], fail_silently=True)
            except Exception:  # an email problem must never block the stock update
                logger.exception("Back-in-stock email failed for alert %s", alert.pk)
    StockAlert.objects.filter(pk__in=[a.pk for a in alerts]).update(notified_at=timezone.now())
    return len(alerts)


def schedule_back_in_stock(product_id):
    """Run notify_back_in_stock once the surrounding transaction has committed."""
    transaction.on_commit(lambda: notify_back_in_stock(product_id))


class StockAlertView(APIView):
    """GET: am I subscribed? PUT: subscribe (only while out of stock). DELETE: unsubscribe."""

    permission_classes = [IsCustomer]

    def get(self, request, product_id):
        return Response({"subscribed": StockAlert.objects.filter(user=request.user, product_id=product_id, notified_at__isnull=True).exists()})

    def put(self, request, product_id):
        product = get_object_or_404(Product.objects.storefront(), pk=product_id)
        if product.stock > 0:
            raise BusinessError("This product is in stock right now.")
        alert, created = StockAlert.objects.get_or_create(user=request.user, product=product)
        if not created and alert.notified_at:  # they were told before; start waiting again
            alert.notified_at = None
            alert.save(update_fields=["notified_at"])
        return Response({"subscribed": True, "message": "We'll let you know when it's back."})

    def delete(self, request, product_id):
        StockAlert.objects.filter(user=request.user, product_id=product_id).delete()
        return Response({"subscribed": False})
