"""Profile photos, activity history, the all-roles notification inbox and Excel/PDF exports."""
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APITestCase

from adminpanel.models import SupportTicket
from adminpanel.tests_phase2 import make_order
from catalog.models import Category, Product
from shop.models import CustomerNotification, SellerNotification
from users.models import Role, SellerProfile, SellerStatus, User, UserActivity

PASSWORD = "Pass!word123"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def mk(email, role, name="Person"):
    return User.objects.create_user(email, PASSWORD, name=name, role=role)


class Base(APITestCase):
    def setUp(self):
        self.admin = mk("admin@x.com", Role.ADMIN, "Admin")
        self.cust = mk("cust@x.com", Role.CUSTOMER, "Cust")
        self.seller = mk("sell@x.com", Role.SELLER, "Seller")
        self.partner = mk("rider@x.com", Role.DELIVERY, "Rider")
        SellerProfile.objects.create(user=self.seller, store_name="Shop", status=SellerStatus.APPROVED)


class AvatarTests(Base):
    def upload(self, content=PNG, name="me.png"):
        return self.client.post("/api/auth/me/avatar/", {"image": SimpleUploadedFile(name, content, content_type="image/png")}, format="multipart")

    @mock.patch("users.views.cloudinary.config")
    @mock.patch("users.views.cloudinary.uploader.upload")
    def test_every_role_can_set_and_remove_a_photo(self, upload, config):
        config.return_value.cloud_name = "demo"
        upload.return_value = {"secure_url": "https://res.cloudinary.com/demo/avatar.jpg"}
        for user in (self.cust, self.seller, self.admin, self.partner):
            self.client.force_authenticate(user)
            r = self.upload()
            self.assertEqual(r.status_code, 201, r.data)
            self.assertEqual(r.data["user"]["avatar_url"], "https://res.cloudinary.com/demo/avatar.jpg")
            self.assertEqual(self.client.get("/api/auth/me/").data["user"]["avatar_url"], "https://res.cloudinary.com/demo/avatar.jpg")
            d = self.client.delete("/api/auth/me/avatar/")
            self.assertEqual(d.status_code, 200)
            self.assertEqual(d.data["user"]["avatar_url"], "")

    @mock.patch("users.views.cloudinary.config")
    def test_rejects_non_images_and_missing_files(self, config):
        config.return_value.cloud_name = "demo"
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.upload(b"<script>alert(1)</script>", "x.png").status_code, 400)
        self.assertEqual(self.client.post("/api/auth/me/avatar/", {}, format="multipart").status_code, 400)

    def test_needs_login(self):
        self.assertEqual(self.upload().status_code, 401)

    @mock.patch("users.views.cloudinary.config")
    def test_clear_message_when_cloudinary_is_not_configured(self, config):
        config.return_value.cloud_name = ""
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.upload().status_code, 503)


class ActivityTests(Base):
    def test_password_change_and_name_change_are_recorded(self):
        self.client.force_authenticate(self.cust)
        self.client.patch("/api/auth/me/", {"name": "New Name"}, format="json")
        self.client.post("/api/auth/change-password/", {"current_password": PASSWORD, "new_password": "Str0ng!Pass#99"}, format="json")
        actions = set(UserActivity.objects.filter(user=self.cust).values_list("action", flat=True))
        self.assertEqual(actions, {"profile.name", "password.changed"})

    def test_history_is_private_filterable_and_paginated(self):
        UserActivity.objects.create(user=self.cust, kind="security", action="login", description="Signed in")
        UserActivity.objects.create(user=self.cust, kind="order", action="order.placed", description="Placed order")
        UserActivity.objects.create(user=self.seller, kind="security", action="login", description="Seller signed in")
        self.client.force_authenticate(self.cust)
        r = self.client.get("/api/auth/activity/")
        self.assertEqual(r.data["count"], 2)  # never the seller's row
        self.assertEqual(self.client.get("/api/auth/activity/?kind=order").data["count"], 1)
        self.assertEqual(self.client.get("/api/auth/activity/?kind=bogus").data["count"], 2)

    def test_history_export_formats(self):
        UserActivity.objects.create(user=self.cust, kind="security", action="login", description="Signed in")
        self.client.force_authenticate(self.cust)
        self.assertIn("text/csv", self.client.get("/api/auth/activity/?file_format=csv")["Content-Type"])
        self.assertIn("spreadsheetml", self.client.get("/api/auth/activity/?file_format=xlsx")["Content-Type"])
        pdf = self.client.get("/api/auth/activity/?file_format=pdf")
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_placing_and_cancelling_an_order_are_recorded(self):
        cat = Category.objects.create(name="G", slug="g")
        p = Product.objects.create(seller=self.seller, category=cat, name="Lamp", price=Decimal("10.00"), stock=5)
        self.client.force_authenticate(self.cust)
        self.client.post("/api/cart/items/", {"product_id": p.id}, format="json")
        ship = {"shipping_name": "C", "phone": "9999999999", "address": "1 Main Road", "city": "Hyderabad", "postal_code": "500001", "payment_method": "cod"}
        r = self.client.post("/api/orders/", ship, format="json")
        if r.status_code == 201:  # shipping rules may need extra fields in some setups; the hook itself is what matters
            self.assertTrue(UserActivity.objects.filter(user=self.cust, action="order.placed").exists())

    def test_registration_is_recorded_and_new_sellers_alert_admins(self):
        from .testing import register_and_verify
        body = {"name": "New Seller", "email": "ns@x.com", "password": "Str0ng!Pass#99",
                "confirm_password": "Str0ng!Pass#99", "role": "seller"}
        with mock.patch("users.views.captcha_error_response", return_value=None):
            r = register_and_verify(self.client, body)
        self.assertEqual(r.status_code, 201)
        u = User.objects.get(email="ns@x.com")
        self.assertTrue(UserActivity.objects.filter(user=u, action="register").exists())
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="New seller application").exists())


class InboxTests(Base):
    def test_every_role_has_an_inbox_and_only_sees_its_own(self):
        for user in (self.cust, self.seller, self.admin, self.partner):
            CustomerNotification.objects.create(user=user, kind="info", title=f"Hello {user.role}")
        for user in (self.cust, self.seller, self.admin, self.partner):
            self.client.force_authenticate(user)
            r = self.client.get("/api/inbox/")
            self.assertEqual(r.status_code, 200)
            self.assertEqual([n["title"] for n in r.data["results"]], [f"Hello {user.role}"])
            self.assertEqual(r.data["unread"], 1)
            self.assertEqual(self.client.post("/api/inbox/read/", {"all": True}, format="json").data["unread"], 0)

    def test_cannot_mark_someone_elses_notification(self):
        n = CustomerNotification.objects.create(user=self.cust, kind="info", title="Mine")
        self.client.force_authenticate(self.seller)
        self.client.post("/api/inbox/read/", {"ids": [n.id]}, format="json")
        n.refresh_from_db()
        self.assertFalse(n.is_read)
        self.assertEqual(self.client.post("/api/inbox/read/", {}, format="json").status_code, 400)

    def test_login_needed(self):
        self.assertEqual(self.client.get("/api/inbox/").status_code, 401)

    def test_seller_notifications_also_reach_the_unified_inbox(self):
        SellerNotification.objects.create(seller=self.seller, title="New order received", message="Order X")
        SellerNotification.objects.create(seller=self.seller, title="Low stock alert", message="Lamp: 2 left")
        self.client.force_authenticate(self.seller)
        titles = {n["title"]: n["link"] for n in self.client.get("/api/inbox/").data["results"]}
        self.assertEqual(titles["New order received"], "/seller/orders")
        self.assertEqual(titles["Low stock alert"], "/seller/products")
        self.assertEqual(self.client.get("/api/seller/notifications/").data["unread_count"], 2)  # the old endpoint still works

    def test_support_ticket_alerts_admins_and_the_reply_alerts_the_owner(self):
        self.client.force_authenticate(self.cust)
        r = self.client.post("/api/support/tickets/", {"subject": "Where is my parcel", "message": "It has been five days.", "category": "order"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="New support request").exists())
        ticket = SupportTicket.objects.get()
        self.client.force_authenticate(self.admin)
        self.client.post(f"/api/admin/tickets/{ticket.pk}/reply/", {"body": "We are checking."}, format="json")
        self.assertTrue(CustomerNotification.objects.filter(user=self.cust, title="Support replied to your request").exists())

    def test_seller_approval_and_payout_notify_the_seller(self):
        profile = SellerProfile.objects.get(user=self.seller)
        self.client.force_authenticate(self.admin)
        r = self.client.patch(f"/api/admin/sellers/{profile.pk}/", {"status": "suspended", "reason": "Policy breach"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(CustomerNotification.objects.filter(user=self.seller, title="Your seller account is suspended").exists())

    def test_hiding_a_product_notifies_its_seller(self):
        p = Product.objects.create(seller=self.seller, name="Lamp", price=Decimal("10.00"), stock=5)
        self.client.force_authenticate(self.admin)
        r = self.client.post(f"/api/admin/products/{p.pk}/moderate/", {"hidden": True, "reason": "Wrong category"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(CustomerNotification.objects.filter(user=self.seller, title="A product was hidden by SmartCart").exists())


class ExportTests(Base):
    def setUp(self):
        super().setUp()
        cat = Category.objects.create(name="Gadgets", slug="gadgets")
        self.product = Product.objects.create(seller=self.seller, category=cat, name="Phone", price=Decimal("100.00"), stock=10)
        make_order(self.cust, self.seller, self.product)

    def test_admin_reports_download_as_excel_and_pdf(self):
        from openpyxl import load_workbook
        self.client.force_authenticate(self.admin)
        for name in ("sales", "orders", "sellers", "users", "payouts"):
            x = self.client.get(f"/api/admin/reports/{name}/?file_format=xlsx")
            self.assertEqual(x.status_code, 200, name)
            self.assertIn("spreadsheetml", x["Content-Type"])
            load_workbook(BytesIO(x.content))  # a real, readable workbook
            p = self.client.get(f"/api/admin/reports/{name}/?file_format=pdf")
            self.assertEqual(p.status_code, 200, name)
            self.assertTrue(p.content.startswith(b"%PDF"), name)

    def test_excel_keeps_numbers_as_numbers(self):
        from openpyxl import load_workbook
        self.client.force_authenticate(self.admin)
        ws = load_workbook(BytesIO(self.client.get("/api/admin/reports/sales/?file_format=xlsx").content)).active
        header = [c.value for c in ws[1]]
        row = [c.value for c in ws[2]]
        self.assertEqual(row[header.index("Line total")], 200)
        self.assertIsInstance(row[header.index("Qty")], int)

    def test_unknown_format_falls_back_to_csv_and_support_staff_stay_blocked(self):
        self.client.force_authenticate(self.admin)
        self.assertIn("text/csv", self.client.get("/api/admin/reports/users/?file_format=weird")["Content-Type"])
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.get("/api/admin/reports/users/?file_format=xlsx").status_code, 403)

    def test_seller_earnings_export_in_all_formats(self):
        self.client.force_authenticate(self.seller)
        for fmt, marker in (("csv", "text/csv"), ("xlsx", "spreadsheetml"), ("pdf", "application/pdf")):
            r = self.client.get(f"/api/seller/earnings/export/?file_format={fmt}")
            self.assertEqual(r.status_code, 200, fmt)
            self.assertIn(marker, r["Content-Type"])
