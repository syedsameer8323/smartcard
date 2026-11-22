from decimal import Decimal

from rest_framework.test import APITestCase
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import RefreshToken

from catalog.models import Product
from shop.models import Order, OrderItem
from users.models import AuditLog, Role, SellerProfile, SellerStatus, User

PASSWORD = "Pass!word123"


class AdminApiTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin@x.com", PASSWORD, name="Admin", role=Role.ADMIN)
        self.customer = User.objects.create_user("cust@x.com", PASSWORD, name="Cust", role=Role.CUSTOMER)
        self.seller = User.objects.create_user("sell@x.com", PASSWORD, name="Seller", role=Role.SELLER)
        self.profile = SellerProfile.objects.create(user=self.seller, store_name="Shop", status=SellerStatus.PENDING)
        # Two products + two sales: guards against join fan-out inflating totals.
        self.p1 = Product.objects.create(seller=self.seller, name="A", price=Decimal("100.00"), stock=3)
        self.p2 = Product.objects.create(seller=self.seller, name="B", price=Decimal("50.00"), stock=0)
        order = Order.objects.create(user=self.customer, shipping_name="C", phone="1", address="x", city="y",
                                     postal_code="500001", total=Decimal("250.00"))
        OrderItem.objects.create(order=order, product=self.p1, seller=self.seller, name="A", price=Decimal("100.00"), quantity=2)
        OrderItem.objects.create(order=order, product=self.p2, seller=self.seller, name="B", price=Decimal("50.00"), quantity=1)
        OrderItem.objects.create(order=order, product=self.p2, seller=self.seller, name="B", price=Decimal("999.00"),
                                 quantity=1, status="cancelled")

    def as_admin(self):
        self.client.force_authenticate(self.admin)

    def test_only_admins_can_use_admin_apis(self):
        for path in ("dashboard", "users", "sellers", "audit-log"):
            self.assertEqual(self.client.get(f"/api/admin/{path}/").status_code, 401)
        for user in (self.customer, self.seller):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get("/api/admin/dashboard/").status_code, 403)
            self.assertEqual(self.client.get("/api/admin/users/").status_code, 403)

    def test_dashboard_numbers(self):
        self.as_admin()
        d = self.client.get("/api/admin/dashboard/").data
        self.assertEqual(d["users"]["total"], 3)
        self.assertEqual(d["users"]["sellers"], 1)
        self.assertEqual(d["sellers"]["pending"], 1)
        self.assertEqual(d["orders"]["total"], 1)
        self.assertEqual(d["orders"]["revenue"], "250.00")  # cancelled item excluded
        self.assertEqual(d["products"]["out_of_stock"], 1)
        self.assertEqual(len(d["chart"]), 14)
        self.assertEqual(d["chart"][-1]["revenue"], "250.00")
        self.assertEqual(d["top_sellers"][0]["revenue"], "250.00")

    def test_user_list_filters(self):
        self.as_admin()
        r = self.client.get("/api/admin/users/", {"role": "seller"})
        self.assertEqual([u["email"] for u in r.data["results"]], ["sell@x.com"])
        r = self.client.get("/api/admin/users/", {"q": "cust"})
        self.assertEqual(r.data["results"][0]["orders_count"], 1)

    def test_block_user_needs_reason_ends_sessions_and_is_audited(self):
        self.as_admin()
        url = f"/api/admin/users/{self.customer.id}/status/"
        RefreshToken.for_user(self.customer)
        self.assertEqual(self.client.post(url, {"is_active": False}, format="json").status_code, 422)
        r = self.client.post(url, {"is_active": False, "reason": "Fraud"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.get(pk=self.customer.pk).is_active)
        self.assertTrue(BlacklistedToken.objects.filter(token__user=self.customer).exists())
        self.assertTrue(AuditLog.objects.filter(action="user.blocked", target_id=str(self.customer.id)).exists())
        self.client.post(url, {"is_active": True}, format="json")
        self.assertTrue(User.objects.get(pk=self.customer.pk).is_active)

    def test_cannot_block_self_or_other_admins(self):
        self.as_admin()
        self.assertEqual(self.client.post(f"/api/admin/users/{self.admin.id}/status/",
                                          {"is_active": False, "reason": "x"}, format="json").status_code, 422)
        other = User.objects.create_user("a2@x.com", PASSWORD, name="A2", role=Role.ADMIN)
        self.assertEqual(self.client.post(f"/api/admin/users/{other.id}/status/",
                                          {"is_active": False, "reason": "x"}, format="json").status_code, 422)

    def test_seller_list_totals_are_not_inflated(self):
        self.as_admin()
        row = self.client.get("/api/admin/sellers/").data["results"][0]
        self.assertEqual(row["products_count"], 2)
        self.assertEqual(row["sales_total"], "250.00")

    def test_approve_reject_and_commission(self):
        self.as_admin()
        url = f"/api/admin/sellers/{self.profile.id}/"
        self.assertEqual(self.client.patch(url, {"status": "rejected"}, format="json").status_code, 422)
        r = self.client.patch(url, {"status": "approved", "commission_rate": "12.5"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, SellerStatus.APPROVED)
        self.assertEqual(self.profile.commission_rate, Decimal("12.50"))
        self.assertEqual(self.profile.reviewed_by, self.admin)
        self.assertEqual(self.client.patch(url, {"commission_rate": "80"}, format="json").status_code, 422)
        r = self.client.patch(url, {"status": "suspended", "reason": "Complaints"}, format="json")
        self.assertEqual(r.data["status_reason"], "Complaints")
        self.assertEqual(AuditLog.objects.filter(action="seller.status").count(), 2)

    def test_audit_log_listing(self):
        self.as_admin()
        self.client.patch(f"/api/admin/sellers/{self.profile.id}/", {"status": "approved"}, format="json")
        r = self.client.get("/api/admin/audit-log/", {"action": "seller"})
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(r.data["results"][0]["actor_email"], "admin@x.com")
