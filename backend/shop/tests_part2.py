from datetime import timedelta
from unittest import mock

from django.utils import timezone
from rest_framework.test import APITestCase

from adminpanel.models import PlatformSetting
from catalog.models import Product, ProductVariant
from users.models import Role, User

from .models import CartItem, CustomerNotification, Order, OrderItem, ReturnRequest, StockAlert

SHIP = {"shipping_name": "Alex", "phone": "+91 98765 43210", "address": "1 Main St", "city": "Hyderabad", "postal_code": "500001", "payment_method": "cod"}


def make_users(case):
    case.seller = User.objects.create_user("s@x.com", "Pass!word123", name="Seller", role=Role.SELLER)
    case.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Priya Sharma", role=Role.CUSTOMER)
    case.admin = User.objects.create_user("a@x.com", "Pass!word123", name="Admin", role=Role.ADMIN)


class VariantTests(APITestCase):
    def setUp(self):
        make_users(self)

    def _shirt(self):
        self.client.force_authenticate(self.seller)
        r = self.client.post("/api/seller/products/", {"name": "Shirt", "price": "20.00", "stock": 0,
                                                        "variants": [{"label": "S", "stock": 2}, {"label": "M", "stock": 3}]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["stock"], 5)  # product stock is the total of its options
        return Product.objects.get(pk=r.data["id"])

    def test_option_required_and_stock_is_per_option(self):
        p = self._shirt()
        s, m = p.variants.get(label="S"), p.variants.get(label="M")
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.post("/api/cart/items/", {"product_id": p.id, "quantity": 1}, format="json").status_code, 422)
        r = self.client.post("/api/cart/items/", {"product_id": p.id, "variant_id": s.id, "quantity": 5}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["cart"]["items"][0]["quantity"], 2)  # capped at that option's stock
        self.assertEqual(r.data["cart"]["items"][0]["variant"]["label"], "S")
        self.client.post("/api/cart/items/", {"product_id": p.id, "variant_id": m.id, "quantity": 1}, format="json")
        self.assertEqual(CartItem.objects.filter(user=self.cust).count(), 2)  # same product, two options, two lines

    def test_checkout_reduces_option_and_product_stock_and_cancel_restores(self):
        p = self._shirt()
        s = p.variants.get(label="S")
        self.client.force_authenticate(self.cust)
        self.client.post("/api/cart/items/", {"product_id": p.id, "variant_id": s.id, "quantity": 2}, format="json")
        r = self.client.post("/api/orders/", SHIP, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["order"]["items"][0]["variant_label"], "S")
        self.assertIn("(S)", r.data["order"]["items"][0]["name"])
        s.refresh_from_db(); p.refresh_from_db()
        self.assertEqual((s.stock, p.stock), (0, 3))
        self.assertEqual(self.client.post("/api/cart/items/", {"product_id": p.id, "variant_id": s.id}, format="json").status_code, 422)  # sold out option
        self.assertEqual(self.client.post(f"/api/orders/{r.data['order']['id']}/cancel/", {"reason": "changed_mind"}, format="json").status_code, 200)
        s.refresh_from_db(); p.refresh_from_db()
        self.assertEqual((s.stock, p.stock), (2, 5))

    def test_editing_options_keeps_total_in_sync(self):
        p = self._shirt()
        self.client.force_authenticate(self.seller)
        rows = [{"id": v.id, "label": v.label, "stock": 10} for v in p.variants.all()] + [{"label": "L", "stock": 1}]
        r = self.client.patch(f"/api/seller/products/{p.id}/", {"variants": rows}, format="json")
        self.assertEqual(r.data["stock"], 21)
        dup = self.client.patch(f"/api/seller/products/{p.id}/", {"variants": [{"label": "m", "stock": 1}, {"label": "M", "stock": 1}]}, format="json")
        self.assertEqual(dup.status_code, 400)


class StockAlertAndNotificationTests(APITestCase):
    def setUp(self):
        make_users(self)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="10.00", stock=0)

    def test_back_in_stock_alert_notifies_once(self):
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.put(f"/api/products/{self.p.id}/notify-me/").status_code, 200)
        self.assertTrue(self.client.get(f"/api/products/{self.p.id}/notify-me/").data["subscribed"])
        self.client.force_authenticate(self.seller)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.patch(f"/api/seller/products/{self.p.id}/", {"stock": 4}, format="json")
        self.assertEqual(CustomerNotification.objects.filter(user=self.cust, kind="stock").count(), 1)
        self.assertIsNotNone(StockAlert.objects.get(user=self.cust).notified_at)
        with self.captureOnCommitCallbacks(execute=True):  # selling out and restocking again must not re-notify without a new request
            self.client.patch(f"/api/seller/products/{self.p.id}/", {"stock": 0}, format="json")
            self.client.patch(f"/api/seller/products/{self.p.id}/", {"stock": 9}, format="json")
        self.assertEqual(CustomerNotification.objects.filter(user=self.cust, kind="stock").count(), 1)

    def test_cannot_subscribe_while_in_stock(self):
        self.p.stock = 3
        self.p.save()
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.put(f"/api/products/{self.p.id}/notify-me/").status_code, 422)

    def test_notification_inbox(self):
        self.p.stock = 3
        self.p.save()
        self.client.force_authenticate(self.cust)
        self.client.post("/api/cart/items/", {"product_id": self.p.id}, format="json")
        self.client.post("/api/orders/", SHIP, format="json")
        r = self.client.get("/api/notifications/")
        self.assertEqual(r.data["unread"], 1)
        self.assertEqual(r.data["results"][0]["title"], "Order placed")
        self.assertEqual(self.client.post("/api/notifications/read/", {"all": True}, format="json").data["unread"], 0)
        self.client.force_authenticate(self.seller)
        self.assertEqual(self.client.get("/api/notifications/").status_code, 403)


class ReturnTests(APITestCase):
    def setUp(self):
        from adminpanel.models import PlatformSetting
        PlatformSetting.objects.update_or_create(pk=1, defaults={"online_refunds_need_approval": False})  # these tests are about sending to the gateway
        make_users(self)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="10.00", stock=5)
        order = Order.objects.create(user=self.cust, shipping_name="A", phone="1", address="x", city="c", postal_code="500001",
                                     total="10.00", subtotal="10.00", payment_method="cod", payment_status="cod_collected")
        self.item = OrderItem.objects.create(order=order, product=self.p, seller=self.seller, name="Lamp", price="10.00", quantity=1,
                                             status="delivered", delivered_at=timezone.now() - timedelta(days=2))
        self.url = f"/api/orders/items/{self.item.id}/return/"

    def test_full_refund_flow(self):
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").status_code, 201)
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").status_code, 422)  # already open
        rid = ReturnRequest.objects.get().id
        self.client.force_authenticate(self.seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/complete/").status_code, 422)  # can't skip steps
        self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/approve/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/received/").status_code, 422)  # the item has not come back yet
        from delivery.models import ReturnPickup
        ReturnPickup.objects.filter(return_request_id=rid).update(status="delivered")              # the rider brought it to the seller
        self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/received/").status_code, 200)
        r = self.client.post(f"/api/seller/returns/{rid}/complete/")
        self.assertEqual(r.data["return"]["status"], "completed")
        self.assertEqual(r.data["return"]["refund_reference"], "manual")  # cash order: refunded outside the gateway
        self.assertEqual(r.data["return"]["refund_amount"], "10.00")
        self.assertTrue(CustomerNotification.objects.filter(user=self.cust, title="Return completed").exists())
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").status_code, 422)  # already returned

    def test_online_refund_uses_gateway(self):
        order = self.item.order
        order.payment_status, order.payment_reference = "paid", "pay_123"
        order.save()
        self.client.force_authenticate(self.cust)
        rid = self.client.post(self.url, {"kind": "refund", "reason": "defective"}, format="json").data["return"]["id"]
        self.client.force_authenticate(self.seller)
        self.client.post(f"/api/seller/returns/{rid}/approve/")
        from delivery.models import ReturnPickup
        ReturnPickup.objects.filter(return_request_id=rid).update(status="delivered")
        self.client.post(f"/api/seller/returns/{rid}/received/")
        with mock.patch("shop.refund_flow.start_refund", return_value="rfnd_1") as refund, self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/seller/returns/{rid}/complete/")
        self.assertEqual(r.data["return"]["refund_reference"], "queued")      # answered at once; the gateway call follows the commit
        refund.assert_called_once()
        from shop.models import ReturnRequest
        self.assertEqual(ReturnRequest.objects.get(pk=rid).refund_reference, "rfnd_1")

    def test_window_and_eligibility_rules(self):
        self.client.force_authenticate(self.cust)
        self.item.delivered_at = timezone.now() - timedelta(days=30)
        self.item.save()
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").status_code, 422)
        self.item.delivered_at = timezone.now()
        self.item.status = "shipped"
        self.item.save()
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").status_code, 422)
        self.item.status = "delivered"
        self.item.save()
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "other"}, format="json").status_code, 422)  # 'other' needs a description
        PlatformSetting.objects.update_or_create(pk=1, defaults={"return_window_days": 0})
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").status_code, 422)  # returns switched off

    def test_reject_needs_reason_and_other_users_blocked(self):
        self.client.force_authenticate(self.cust)
        rid = self.client.post(self.url, {"kind": "replacement", "reason": "wrong_item"}, format="json").data["return"]["id"]
        other_seller = User.objects.create_user("s2@x.com", "Pass!word123", name="S2", role=Role.SELLER)
        self.client.force_authenticate(other_seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/approve/").status_code, 422)  # not their item
        self.client.force_authenticate(self.seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/reject/").status_code, 422)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/reject/", {"note": "Used item"}, format="json").data["return"]["status"], "rejected")
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").status_code, 201)  # rejected -> may ask again

    def test_customer_can_cancel_only_undecided_request(self):
        self.client.force_authenticate(self.cust)
        rid = self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").data["return"]["id"]
        self.assertEqual(self.client.post(f"/api/returns/{rid}/cancel/").status_code, 200)
        rid = self.client.post(self.url, {"kind": "refund", "reason": "damaged"}, format="json").data["return"]["id"]
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/returns/{rid}/approve/").status_code, 200)
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.post(f"/api/returns/{rid}/cancel/").status_code, 422)

    def test_order_payload_tells_ui_whether_return_is_possible(self):
        self.client.force_authenticate(self.cust)
        info = self.client.get(f"/api/orders/{self.item.order_id}/").data["items"][0]["return_info"]
        self.assertTrue(info["can_request"])


class InvoiceAndProfileTests(APITestCase):
    def setUp(self):
        make_users(self)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="10.00", stock=5)
        self.order = Order.objects.create(user=self.cust, shipping_name="A", phone="1", address="x", city="c", postal_code="500001", total="10.00")
        OrderItem.objects.create(order=self.order, product=self.p, seller=self.seller, name="Lamp", price="10.00", quantity=1, status="delivered")

    def test_invoice_is_a_pdf_for_the_owner_only(self):
        self.client.force_authenticate(self.cust)
        r = self.client.get(f"/api/orders/{self.order.id}/invoice/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        stranger = User.objects.create_user("o@x.com", "Pass!word123", name="O", role=Role.CUSTOMER)
        self.client.force_authenticate(stranger)
        self.assertEqual(self.client.get(f"/api/orders/{self.order.id}/invoice/").status_code, 404)

    def test_profile_name_and_password(self):
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.patch("/api/auth/me/", {"name": "  Priya   S  "}, format="json").data["user"]["name"], "Priya S")
        self.assertEqual(self.client.patch("/api/auth/me/", {"name": "x"}, format="json").status_code, 422)
        self.assertEqual(self.client.post("/api/auth/change-password/", {"current_password": "wrong", "new_password": "Brand!new-Pass9"}, format="json").status_code, 422)
        self.assertEqual(self.client.post("/api/auth/change-password/", {"current_password": "Pass!word123", "new_password": "123"}, format="json").status_code, 422)
        self.assertEqual(self.client.post("/api/auth/change-password/", {"current_password": "Pass!word123", "new_password": "Brand!new-Pass9"}, format="json").status_code, 200)
        self.cust.refresh_from_db()
        self.assertTrue(self.cust.check_password("Brand!new-Pass9"))
