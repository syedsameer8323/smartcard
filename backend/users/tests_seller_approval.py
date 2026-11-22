from decimal import Decimal

from django.test import override_settings
from rest_framework.test import APITestCase

from catalog.models import Product

from .models import Role, SellerProfile, SellerStatus, User

PASSWORD = "Pass!word123"


def make_product(seller, name):
    return Product.objects.create(seller=seller, name=name, price=Decimal("100.00"), stock=5)


class SellerApprovalTests(APITestCase):
    def setUp(self):
        def seller(email, status=None):
            user = User.objects.create_user(email, PASSWORD, name=email.split("@")[0], role=Role.SELLER)
            if status:
                SellerProfile.objects.create(user=user, store_name=user.name, status=status)
            return user

        self.approved = seller("approved@x.com", SellerStatus.APPROVED)
        self.pending = seller("pending@x.com", SellerStatus.PENDING)
        self.suspended = seller("suspended@x.com", SellerStatus.SUSPENDED)
        self.legacy = seller("legacy@x.com")  # no profile: created before approvals existed
        self.customer = User.objects.create_user("cust@x.com", PASSWORD, name="Cust", role=Role.CUSTOMER)
        self.products = {s.email: make_product(s, f"Item of {s.email}") for s in
                         (self.approved, self.pending, self.suspended, self.legacy)}

    def listed_names(self):
        return {p["name"] for p in self.client.get("/api/products/").data["results"]}

    def test_storefront_shows_only_approved_and_legacy_sellers(self):
        self.assertEqual(
            self.listed_names(),
            {"Item of approved@x.com", "Item of legacy@x.com"},
        )

    def test_hidden_product_detail_is_404(self):
        self.assertEqual(self.client.get(f"/api/products/{self.products['pending@x.com'].id}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/products/{self.products['approved@x.com'].id}/").status_code, 200)

    def test_customer_cannot_add_hidden_product_to_cart(self):
        self.client.force_authenticate(self.customer)
        r = self.client.post("/api/cart/items/", {"product_id": self.products["pending@x.com"].id, "quantity": 1}, format="json")
        self.assertEqual(r.status_code, 404)

    @override_settings(SELLER_APPROVAL_REQUIRED=False)
    def test_switch_off_shows_everything(self):
        self.assertEqual(len(self.listed_names()), 4)

    def test_seller_still_sees_own_pending_products(self):
        self.client.force_authenticate(self.pending)
        r = self.client.get("/api/seller/products/")
        self.assertEqual([p["name"] for p in r.data["results"]], ["Item of pending@x.com"])

    def test_registering_as_seller_creates_pending_profile(self):
        body = {"name": "New Shop", "email": "new@x.com", "password": "Str0ng!Pass#99",
                "confirm_password": "Str0ng!Pass#99", "role": "seller"}
        r = self.client.post("/api/auth/register/", body, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["user"]["seller_status"], "pending")
        self.assertEqual(User.objects.get(email="new@x.com").seller_profile.status, SellerStatus.PENDING)

    def test_registering_as_customer_has_no_seller_status(self):
        body = {"name": "Buyer", "email": "buyer@x.com", "password": "Str0ng!Pass#99",
                "confirm_password": "Str0ng!Pass#99", "role": "customer"}
        r = self.client.post("/api/auth/register/", body, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertIsNone(r.data["user"]["seller_status"])

    def test_seller_profile_endpoint(self):
        self.client.force_authenticate(self.pending)
        self.assertEqual(self.client.get("/api/seller/profile/").data["status"], "pending")
        r = self.client.patch("/api/seller/profile/", {"store_name": "My Shop"}, format="json")
        self.assertEqual(r.data["store_name"], "My Shop")
        self.client.force_authenticate(self.legacy)
        self.assertEqual(self.client.get("/api/seller/profile/").data["status"], "approved")
        self.client.force_authenticate(self.customer)
        self.assertEqual(self.client.get("/api/seller/profile/").status_code, 403)
