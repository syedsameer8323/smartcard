import hashlib
import hmac
import json
import os
from decimal import Decimal
from unittest import mock

from rest_framework.test import APITestCase

from catalog.models import Category, Product
from shop.models import Coupon, Order, OrderItem
from users.models import AuditLog, Role, SellerProfile, SellerStatus, User

from .models import AdminAccess, AdminLevel, Banner, PlatformSetting, SellerPayout, SupportTicket

PASSWORD = "Pass!word123"
STRONG = "Str0ng!Pass#99"


def make_order(customer, seller, product, qty=2, method="cod", status="pending", payment_status="cod_pending",
               shipping_fee="0.00", razorpay_order_id=""):
    subtotal = product.price * qty
    total = subtotal + Decimal(shipping_fee)
    order = Order.objects.create(
        user=customer, shipping_name="C", phone="1", address="x", city="y", postal_code="500001", payment_method=method,
        payment_status=payment_status, subtotal=subtotal, shipping_fee=Decimal(shipping_fee), total=total,
        razorpay_order_id=razorpay_order_id)
    item = OrderItem.objects.create(order=order, product=product, seller=seller, name=product.name,
                                    price=product.price, quantity=qty, status=status)
    return order, item


class Base(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin@x.com", PASSWORD, name="Admin", role=Role.ADMIN)
        self.support = User.objects.create_user("support@x.com", PASSWORD, name="Support", role=Role.ADMIN)
        AdminAccess.objects.create(user=self.support, level=AdminLevel.SUPPORT)
        self.customer = User.objects.create_user("cust@x.com", PASSWORD, name="Cust", role=Role.CUSTOMER)
        self.other = User.objects.create_user("other@x.com", PASSWORD, name="Other", role=Role.CUSTOMER)
        self.seller = User.objects.create_user("sell@x.com", PASSWORD, name="Seller", role=Role.SELLER)
        self.profile = SellerProfile.objects.create(user=self.seller, store_name="Shop", status=SellerStatus.APPROVED)
        self.cat = Category.objects.create(name="Gadgets", slug="gadgets")
        self.product = Product.objects.create(seller=self.seller, category=self.cat, name="Phone", price=Decimal("100.00"), stock=10)

    def login(self, user):
        self.client.force_authenticate(user)


class PermissionLevelTests(Base):
    def test_support_staff_can_read_but_not_change_or_see_money(self):
        order, _ = make_order(self.customer, self.seller, self.product)
        self.login(self.support)
        self.assertEqual(self.client.get("/api/admin/orders/").status_code, 200)
        self.assertEqual(self.client.get(f"/api/admin/orders/{order.id}/").status_code, 200)
        self.assertEqual(self.client.get("/api/admin/users/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/admin/users/{self.customer.id}/status/", {"is_active": False, "reason": "x"}, format="json").status_code, 403)
        self.assertEqual(self.client.post(f"/api/admin/orders/{order.id}/cancel/", {"note": "x"}, format="json").status_code, 403)
        for path in ("finance", "payments", "settings", "audit-log", "staff", "coupons", "banners"):
            self.assertEqual(self.client.get(f"/api/admin/{path}/").status_code, 403, path)

    def test_me_reports_level(self):
        self.login(self.support)
        self.assertEqual(self.client.get("/api/admin/me/").data["level"], "support")
        self.login(self.admin)
        self.assertEqual(self.client.get("/api/admin/me/").data["level"], "super")


class ProductAndCategoryTests(Base):
    def test_hide_restore_and_storefront(self):
        self.login(self.admin)
        url = f"/api/admin/products/{self.product.id}/moderate/"
        self.assertEqual(self.client.post(url, {"hidden": True}, format="json").status_code, 422)
        self.assertEqual(self.client.post(url, {"hidden": True, "reason": "Counterfeit"}, format="json").status_code, 200)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(f"/api/products/{self.product.id}/").status_code, 404)
        self.login(self.seller)
        row = self.client.get("/api/seller/products/").data["results"][0]
        self.assertTrue(row["admin_hidden"])
        self.assertEqual(row["admin_hidden_reason"], "Counterfeit")
        # a seller cannot lift the block themselves
        self.client.patch(f"/api/seller/products/{self.product.id}/", {"admin_hidden": False}, format="json")
        self.product.refresh_from_db()
        self.assertTrue(self.product.admin_hidden)
        self.login(self.admin)
        self.client.post(url, {"hidden": False}, format="json")
        self.product.refresh_from_db()
        self.assertFalse(self.product.admin_hidden)
        self.assertTrue(AuditLog.objects.filter(action="product.hidden").exists())

    def test_bulk_and_delete(self):
        p2 = Product.objects.create(seller=self.seller, name="B", price=Decimal("5.00"), stock=1)
        self.login(self.admin)
        r = self.client.post("/api/admin/products/bulk/", {"ids": [self.product.id, p2.id], "hidden": True, "reason": "Review"}, format="json")
        self.assertEqual(r.data["updated"], 2)
        self.assertEqual(self.client.post("/api/admin/products/bulk/", {"ids": [], "hidden": True, "reason": "x"}, format="json").status_code, 422)
        self.assertEqual(self.client.delete(f"/api/admin/products/{p2.id}/").status_code, 204)
        self.assertFalse(Product.objects.filter(pk=p2.id).exists())

    def test_product_list_filters(self):
        Product.objects.create(seller=self.seller, name="Empty", price=Decimal("5.00"), stock=0)
        self.login(self.admin)
        self.assertEqual(self.client.get("/api/admin/products/", {"state": "out"}).data["count"], 1)
        self.assertEqual(self.client.get("/api/admin/products/", {"q": "phone"}).data["count"], 1)

    def test_categories(self):
        self.login(self.admin)
        r = self.client.post("/api/admin/categories/", {"name": "Home & Kitchen", "icon": "🏠"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["slug"], "home-kitchen")
        self.assertEqual(self.client.post("/api/admin/categories/", {"name": "gadgets"}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/admin/categories/{self.cat.id}/").status_code, 422)  # has a product
        self.assertEqual(self.client.delete(f"/api/admin/categories/{r.data['id']}/").status_code, 204)
        self.assertEqual(self.client.patch(f"/api/admin/categories/{self.cat.id}/", {"name": "Smart Gadgets"}, format="json").data["name"], "Smart Gadgets")  # "Electronics" is seeded by a migration


class OrderTests(Base):
    def setUp(self):
        super().setUp()
        from adminpanel.models import PlatformSetting
        PlatformSetting.objects.update_or_create(pk=1, defaults={"online_refunds_need_approval": False})  # the cancel tests check the gateway call

    def test_list_search_and_detail(self):
        order, _ = make_order(self.customer, self.seller, self.product)
        self.login(self.admin)
        self.assertEqual(self.client.get("/api/admin/orders/", {"q": order.code}).data["count"], 1)
        self.assertEqual(self.client.get("/api/admin/orders/", {"q": "nobody@nowhere"}).data["count"], 0)
        detail = self.client.get(f"/api/admin/orders/{order.id}/").data
        self.assertEqual(detail["items"][0]["name"], "Phone")
        self.assertEqual(detail["customer_email"], "cust@x.com")

    def test_status_override_and_cod_collection(self):
        order, item = make_order(self.customer, self.seller, self.product)
        self.login(self.admin)
        url = f"/api/admin/orders/{order.id}/items/{item.id}/status/"
        self.assertEqual(self.client.post(url, {"status": "cancelled"}, format="json").status_code, 422)
        self.client.post(url, {"status": "delivered"}, format="json")
        order.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(item.status, "delivered")
        self.assertIsNotNone(item.delivered_at)
        self.assertEqual(order.payment_status, "cod_collected")
        self.client.post(url, {"status": "shipped"}, format="json")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "cod_pending")

    def test_cancel_cod_order_restores_stock(self):
        order, item = make_order(self.customer, self.seller, self.product, qty=3)
        self.login(self.admin)
        url = f"/api/admin/orders/{order.id}/cancel/"
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 422)
        self.assertEqual(self.client.post(url, {"note": "Customer called"}, format="json").status_code, 200)
        item.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(item.status, "cancelled")
        self.assertEqual(item.cancelled_by, "admin")
        self.assertEqual(self.product.stock, 13)
        self.assertEqual(self.client.post(url, {"note": "again"}, format="json").status_code, 422)

    def test_cancel_paid_order_refunds_items_and_shipping(self):
        order, item = make_order(self.customer, self.seller, self.product, qty=2, method="razorpay",
                                 payment_status="paid", shipping_fee="40.00", status="confirmed")
        self.login(self.admin)
        with mock.patch("shop.refund_flow.start_refund", return_value="rfnd_1") as refund, self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/admin/orders/{order.id}/cancel/", {"note": "Fraud check"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(refund.call_args[0][1], Decimal("240.00"))
        self.assertEqual(r.data["refunded"], "240.00")
        item.refresh_from_db()
        self.assertEqual(item.refund_amount, Decimal("240.00"))

    def test_a_gateway_failure_does_not_block_an_admin_cancellation(self):
        from shop.models import Refund
        from shop.refunds import RefundError
        order, item = make_order(self.customer, self.seller, self.product, method="razorpay", payment_status="paid", status="confirmed")
        self.login(self.admin)
        with mock.patch("shop.refund_flow.start_refund", side_effect=RefundError("down")), self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/admin/orders/{order.id}/cancel/", {"note": "x"}, format="json")
        self.assertEqual(r.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.status, "cancelled")
        self.assertEqual(Refund.objects.get(order=order).status, "failed")   # kept and retried by the job, never lost

    def test_payment_overview_totals(self):
        make_order(self.customer, self.seller, self.product, method="razorpay", payment_status="paid", qty=1)
        make_order(self.customer, self.seller, self.product, qty=2)
        self.login(self.admin)
        r = self.client.get("/api/admin/payments/")
        self.assertEqual(r.data["summary"]["paid"], "100.00")
        self.assertEqual(r.data["summary"]["cod_pending"], "200.00")
        self.assertEqual(r.data["count"], 2)


class FinanceTests(Base):
    def setUp(self):
        super().setUp()
        self.order, self.item = make_order(self.customer, self.seller, self.product, qty=2, status="delivered")
        make_order(self.customer, self.seller, self.product, qty=1, status="shipped")  # in progress, not yet earned

    def row(self):
        return self.client.get("/api/admin/finance/").data["results"][0]

    def test_ledger_math(self):
        self.login(self.admin)
        row = self.row()
        self.assertEqual((row["gross"], row["commission"], row["net"], row["balance"], row["in_progress"]),
                         ("200.00", "20.00", "180.00", "180.00", "100.00"))

    def test_payout_cannot_exceed_balance(self):
        self.login(self.admin)
        url = "/api/admin/finance/payouts/"
        self.assertEqual(self.client.post(url, {"profile_id": self.profile.id, "amount": "500"}, format="json").status_code, 422)
        self.assertEqual(self.client.post(url, {"profile_id": self.profile.id, "amount": "0"}, format="json").status_code, 422)
        r = self.client.post(url, {"profile_id": self.profile.id, "amount": "100", "reference": "UTR123"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["ledger"]["balance"], "80.00")
        self.assertEqual(SellerPayout.objects.count(), 1)
        self.assertEqual(self.client.get("/api/admin/finance/payouts/").data["count"], 1)

    def test_csv_reports(self):
        Product.objects.filter(pk=self.product.pk).update(name="=HYPERLINK(1)")
        OrderItem.objects.filter(pk=self.item.pk).update(name="=HYPERLINK(1)")
        self.login(self.admin)
        r = self.client.get("/api/admin/reports/sales/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", r["Content-Type"])
        body = r.content.decode("utf-8-sig")
        self.assertIn("Order,Date,Customer", body)
        self.assertIn("'=HYPERLINK(1)", body)
        for name in ("orders", "sellers", "users", "payouts"):
            self.assertEqual(self.client.get(f"/api/admin/reports/{name}/").status_code, 200, name)
        self.assertEqual(self.client.get("/api/admin/reports/nope/").status_code, 422)


class MarketingTests(Base):
    def test_platform_coupon_rules(self):
        self.login(self.admin)
        r = self.client.post("/api/admin/coupons/", {"code": "diwali10", "discount_type": "percentage", "discount_value": "10"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["code"], "DIWALI10")
        self.assertIsNone(r.data["seller_id"])
        self.assertEqual(self.client.post("/api/admin/coupons/", {"code": "DIWALI10", "discount_type": "fixed", "discount_value": "5"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/admin/coupons/", {"code": "BIG", "discount_type": "percentage", "discount_value": "150"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(f"/api/admin/coupons/{r.data['id']}/", {"is_active": False}, format="json").data["is_active"], False)
        Coupon.objects.filter(pk=r.data["id"]).update(usage_count=1)
        self.assertEqual(self.client.delete(f"/api/admin/coupons/{r.data['id']}/").status_code, 422)

    def test_seller_coupon_only_toggle(self):
        c = Coupon.objects.create(code="SELLER5", discount_type="fixed", discount_value=Decimal("5"), seller=self.seller)
        self.login(self.admin)
        self.assertEqual(self.client.patch(f"/api/admin/coupons/{c.id}/", {"discount_value": "50"}, format="json").status_code, 422)
        self.assertEqual(self.client.patch(f"/api/admin/coupons/{c.id}/", {"is_active": False}, format="json").status_code, 200)

    def test_banners(self):
        self.login(self.admin)
        base = {"title": "Sale", "image_url": "https://img.example/x.jpg"}
        self.assertEqual(self.client.post("/api/admin/banners/", {**base, "link_url": "javascript:alert(1)"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/admin/banners/", {**base, "image_url": "http://img.example/x.jpg"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/admin/banners/", {**base, "link_url": "/products"}, format="json").status_code, 201)
        Banner.objects.create(title="Off", image_url="https://img.example/y.jpg", is_active=False)
        self.client.force_authenticate(None)
        shown = self.client.get("/api/banners/").data
        self.assertEqual([b["title"] for b in shown], ["Sale"])

    def test_settings_and_shipping_rule(self):
        self.login(self.admin)
        r = self.client.put("/api/admin/settings/", {"shipping_fee": "40", "free_shipping_above": "500", "gst_percent": "18"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.put("/api/admin/settings/", {"shipping_fee": "40", "free_shipping_above": "0", "gst_percent": "99"}, format="json").status_code, 400)
        setting = PlatformSetting.load()
        # SmartCart promises free shipping: the old fee settings are ignored and customers are never charged.
        self.assertEqual(setting.shipping_for(Decimal("499.99")), Decimal("0.00"))
        self.assertEqual(setting.shipping_for(Decimal("500.00")), Decimal("0.00"))
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/store-settings/").data["gst_percent"], "18.00")

    def test_default_settings_keep_shipping_free(self):
        self.assertEqual(PlatformSetting.load().shipping_for(Decimal("10.00")), Decimal("0.00"))


class SupportTests(Base):
    def test_ticket_lifecycle(self):
        order, _ = make_order(self.customer, self.seller, self.product)
        self.login(self.customer)
        r = self.client.post("/api/support/tickets/", {"subject": "Late delivery", "message": "Where is my order?", "category": "order", "order_id": order.id}, format="json")
        self.assertEqual(r.status_code, 201)
        tid = r.data["id"]
        self.assertEqual(r.data["order_code"], order.code)
        self.assertEqual(len(r.data["messages"]), 1)
        # other customers cannot see or reply to it
        self.login(self.other)
        self.assertEqual(self.client.get(f"/api/support/tickets/{tid}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/support/tickets/{tid}/messages/", {"body": "hi there"}, format="json").status_code, 404)
        # staff reply
        self.login(self.support)
        r = self.client.post(f"/api/admin/tickets/{tid}/reply/", {"body": "We are checking."}, format="json")
        self.assertEqual(r.data["status"], "pending")
        self.assertTrue(r.data["messages"][-1]["is_staff"])
        self.assertEqual(self.client.get("/api/admin/tickets/", {"status": "pending"}).data["count"], 1)
        # customer answers: back to open
        self.login(self.customer)
        r = self.client.post(f"/api/support/tickets/{tid}/messages/", {"body": "Thanks, any update?"}, format="json")
        self.assertEqual(r.data["status"], "open")
        # staff closes: no more replies
        self.login(self.support)
        self.client.post(f"/api/admin/tickets/{tid}/reply/", {"status": "closed"}, format="json")
        self.login(self.customer)
        self.assertEqual(self.client.post(f"/api/support/tickets/{tid}/messages/", {"body": "hello again"}, format="json").status_code, 422)

    def test_validation_and_limits(self):
        self.login(self.customer)
        self.assertEqual(self.client.post("/api/support/tickets/", {"subject": "x", "message": "short"}, format="json").status_code, 422)
        foreign, _ = make_order(self.other, self.seller, self.product)
        self.assertEqual(self.client.post("/api/support/tickets/", {"subject": "Hello", "message": "About an order", "order_id": foreign.id}, format="json").status_code, 422)
        for i in range(10):
            SupportTicket.objects.create(user=self.customer, subject=f"t{i}")
        self.assertEqual(self.client.post("/api/support/tickets/", {"subject": "One more", "message": "Please help"}, format="json").status_code, 422)

    def test_sellers_can_raise_tickets_for_their_orders(self):
        order, _ = make_order(self.customer, self.seller, self.product)
        self.login(self.seller)
        r = self.client.post("/api/support/tickets/", {"subject": "Payout question", "message": "When is my payout?", "category": "seller", "order_id": order.id}, format="json")
        self.assertEqual(r.status_code, 201)
        self.login(self.admin)
        self.assertEqual(self.client.get("/api/admin/tickets/", {"role": "seller"}).data["count"], 1)


class StaffTests(Base):
    def test_create_and_guard_rails(self):
        self.login(self.admin)
        body = {"name": "New Staff", "email": "Staff@X.com", "password": STRONG, "level": "support"}
        r = self.client.post("/api/admin/staff/", body, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["level"], "support")
        self.assertEqual(self.client.post("/api/admin/staff/", {**body, "email": "staff@x.com"}, format="json").status_code, 422)
        self.assertEqual(self.client.post("/api/admin/staff/", {**body, "email": "weak@x.com", "password": "123"}, format="json").status_code, 422)
        self.assertEqual(self.client.patch(f"/api/admin/staff/{self.admin.id}/", {"level": "support"}, format="json").status_code, 422)
        new_id = r.data["id"]
        self.assertEqual(self.client.patch(f"/api/admin/staff/{new_id}/", {"is_active": False}, format="json").data["is_active"], False)

    def test_last_super_admin_is_protected(self):
        second = User.objects.create_user("second@x.com", PASSWORD, name="Second", role=Role.ADMIN)
        self.login(second)
        self.assertEqual(self.client.patch(f"/api/admin/staff/{self.admin.id}/", {"is_active": False}, format="json").status_code, 200)
        # `second` is now the only active super admin; a support admin must not be able to demote them (403) ...
        self.login(self.support)
        self.assertEqual(self.client.patch(f"/api/admin/staff/{second.id}/", {"level": "support"}, format="json").status_code, 403)
        # ... and a super admin cannot remove the last one (here: demote via a fresh super is impossible, so check the rule directly)
        from .staff_views import other_active_supers
        self.assertFalse(other_active_supers(second))


class WebhookTests(Base):
    URL = "/api/payments/razorpay/webhook/"

    def post(self, payload, secret="whsec", sign=True):
        body = json.dumps(payload).encode()
        sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest() if sign else ""
        return self.client.post(self.URL, data=body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)

    def event(self, name="payment.captured", order_id="order_abc", amount=20000, status="captured"):
        return {"event": name, "payload": {"payment": {"entity": {"id": "pay_1", "order_id": order_id, "amount": amount, "currency": "INR", "status": status}}}}

    def setUp(self):
        super().setUp()
        self.order, self.item = make_order(self.customer, self.seller, self.product, method="razorpay",
                                           payment_status="pending", razorpay_order_id="order_abc")
        patcher = mock.patch.dict(os.environ, {"RAZORPAY_WEBHOOK_SECRET": "whsec"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_rejects_bad_or_missing_signature(self):
        self.assertEqual(self.post(self.event(), sign=False).status_code, 400)
        self.assertEqual(self.post(self.event(), secret="wrong").status_code, 400)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, "pending")

    def test_not_configured_is_503(self):
        with mock.patch.dict(os.environ, {"RAZORPAY_WEBHOOK_SECRET": ""}):
            self.assertEqual(self.post(self.event()).status_code, 503)

    def test_captured_marks_paid_once(self):
        self.assertEqual(self.post(self.event()).data["status"], "paid")
        self.order.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.order.payment_status, "paid")
        self.assertEqual(self.order.payment_reference, "pay_1")
        self.assertEqual(self.item.status, "pending")   # only the seller's Confirm button confirms an order
        self.assertEqual(self.post(self.event()).data["status"], "duplicate")  # replay is harmless

    def test_amount_mismatch_is_not_accepted(self):
        self.assertEqual(self.post(self.event(amount=100)).data["status"], "mismatch")
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, "pending")

    def test_failed_then_unknown_and_cancelled(self):
        self.assertEqual(self.post(self.event("payment.failed")).data["status"], "recorded")
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, "failed")
        self.assertEqual(self.post(self.event(order_id="order_unknown")).data["status"], "unknown-order")
        OrderItem.objects.filter(pk=self.item.pk).update(status="cancelled")
        with self.captureOnCommitCallbacks(execute=False):
            self.assertEqual(self.post(self.event()).data["status"], "refunded_late")   # money for a cancelled order is refunded, not just logged
        self.assertTrue(AuditLog.objects.filter(action="payment.captured_on_cancelled").exists())
