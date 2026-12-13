from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from .models import Role, SellerProfile, SellerStatus, User

URL = "/api/auth/google/"


def verified(email="new@x.com", name="Nina Seller"):
    return mock.patch("users.views.verify_google_id_token", return_value={"email": email, "name": name})


@override_settings(GOOGLE_CLIENT_ID="test-client")
class GoogleRoleTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_unknown_google_user_is_asked_for_a_role_and_nothing_is_created(self):
        with verified():
            r = self.client.post(URL, {"credential": "tok"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data["needs_role"])
        self.assertNotIn("access", r.data)
        self.assertFalse(User.objects.filter(email="new@x.com").exists())

    def test_choosing_seller_creates_a_pending_seller(self):
        with verified():
            r = self.client.post(URL, {"credential": "tok", "intent": "seller"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data["created"])
        user = User.objects.get(email="new@x.com")
        self.assertEqual(user.role, Role.SELLER)
        self.assertEqual(SellerProfile.objects.get(user=user).status, SellerStatus.PENDING)
        self.assertEqual(r.data["user"]["role"], "seller")

    def test_choosing_customer_creates_a_shopper(self):
        with verified():
            r = self.client.post(URL, {"credential": "tok", "intent": "customer"}, format="json")
        self.assertEqual(User.objects.get(email="new@x.com").role, Role.CUSTOMER)
        self.assertFalse(SellerProfile.objects.filter(user__email="new@x.com").exists())
        self.assertIn("access", r.data)

    def test_privileged_or_junk_intents_are_never_accepted(self):
        for bad in ("admin", "delivery", "", None, 5, "SELLER ", ["seller"], {"role": "seller"}, True):
            with verified():
                r = self.client.post(URL, {"credential": "tok", "intent": bad}, format="json")
            self.assertTrue(r.data.get("needs_role"), bad)
        self.assertFalse(User.objects.filter(email="new@x.com").exists())

    def test_existing_accounts_keep_their_role_whatever_the_request_says(self):
        seller = User.objects.create_user("s@x.com", None, name="Sam", role=Role.SELLER)
        with verified("s@x.com"):
            r = self.client.post(URL, {"credential": "tok", "intent": "customer"}, format="json")
        self.assertEqual(r.data["user"]["role"], "seller")
        self.assertFalse(r.data["created"])
        seller.refresh_from_db()
        self.assertEqual(seller.role, Role.SELLER)

        shopper = User.objects.create_user("c@x.com", None, name="Cal", role=Role.CUSTOMER)
        with verified("c@x.com"):
            r = self.client.post(URL, {"credential": "tok", "intent": "seller"}, format="json")
        self.assertEqual(r.data["user"]["role"], "customer")  # can't turn into a seller by picking it at Google sign-in
        shopper.refresh_from_db()
        self.assertEqual(shopper.role, Role.CUSTOMER)

    def test_admins_still_cannot_use_google(self):
        User.objects.create_user("a@x.com", None, name="Ada", role=Role.ADMIN)
        with verified("a@x.com"):
            r = self.client.post(URL, {"credential": "tok", "intent": "customer"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_new_seller_via_google_alerts_admins_and_has_no_password(self):
        from shop.models import CustomerNotification
        admin = User.objects.create_user("boss@x.com", None, name="Boss", role=Role.ADMIN)
        with verified():
            self.client.post(URL, {"credential": "tok", "intent": "seller"}, format="json")
        self.assertTrue(CustomerNotification.objects.filter(user=admin, title="New seller application").exists())
        self.assertFalse(User.objects.get(email="new@x.com").has_usable_password())

    def test_a_second_google_sign_in_does_not_create_a_second_account(self):
        with verified():
            self.client.post(URL, {"credential": "tok", "intent": "seller"}, format="json")
            again = self.client.post(URL, {"credential": "tok"}, format="json")  # no intent needed once the account exists
        self.assertEqual(User.objects.filter(email="new@x.com").count(), 1)
        self.assertFalse(again.data["created"])
        self.assertEqual(again.data["user"]["role"], "seller")
