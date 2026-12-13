from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from shop.models import CustomerNotification

from .models import PendingRegistration, Role, SellerProfile, SellerStatus, User
from .testing import REGISTER_URL, VERIFY_URL, request_signup

RESEND_URL = "/api/auth/register/resend/"
PASSWORD = "Str0ng!Pass#99"
BODY = {"name": "Ria Shah", "email": "ria@x.com", "password": PASSWORD, "confirm_password": PASSWORD, "role": "customer"}


class RegistrationEmailVerificationTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def signup(self, **over):
        return request_signup(self.client, {**BODY, **over})

    def verify(self, challenge_id, code):
        return self.client.post(VERIFY_URL, {"challenge_id": challenge_id, "code": code}, format="json")

    # --- step 1 ---------------------------------------------------------------------------------------------
    def test_signing_up_emails_a_code_and_creates_no_account(self):
        r, code = self.signup()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data["verification_required"])
        self.assertNotIn("user", r.data)
        self.assertNotIn("access", r.data)
        self.assertEqual(len(code), 6)
        self.assertFalse(User.objects.filter(email="ria@x.com").exists())
        pending = PendingRegistration.objects.get(email="ria@x.com")
        self.assertNotEqual(pending.password_hash, PASSWORD)  # only a hash is ever held
        self.assertNotEqual(pending.code_hash, code)

    def test_the_verification_email_really_goes_out_with_the_code(self):
        r = self.client.post(REGISTER_URL, BODY, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ria@x.com"])
        code = PendingRegistration.objects.get().challenge_id  # just to prove a row exists; the code is in the mail
        self.assertTrue(code)
        self.assertRegex(mail.outbox[0].body, r"\b\d{6}\b")

    def test_an_email_that_already_has_an_account_is_still_refused_up_front(self):
        User.objects.create_user("ria@x.com", PASSWORD, name="Existing", role=Role.CUSTOMER)
        r, code = self.signup()
        self.assertEqual(r.status_code, 409)
        self.assertIsNone(code)
        self.assertFalse(PendingRegistration.objects.exists())

    def test_invalid_forms_never_reach_the_email_step(self):
        for over in ({"email": "nope"}, {"confirm_password": "different"}, {"role": "admin"}, {"role": "delivery"}):
            r, code = self.signup(**over)
            self.assertEqual(r.status_code, 400, over)
            self.assertIsNone(code)
        self.assertFalse(PendingRegistration.objects.exists())

    def test_if_the_email_cannot_be_sent_nothing_is_kept(self):
        with mock.patch("users.views.send_registration_otp_email", side_effect=RuntimeError("smtp down")):
            r = self.client.post(REGISTER_URL, BODY, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertFalse(PendingRegistration.objects.exists())
        self.assertFalse(User.objects.exists())

    def test_signing_up_again_replaces_the_earlier_unverified_attempt(self):
        first, old_code = self.signup()
        second, new_code = self.signup()
        self.assertEqual(PendingRegistration.objects.filter(email="ria@x.com").count(), 1)
        self.assertEqual(self.verify(first.data["challenge_id"], old_code).status_code, 400)
        self.assertEqual(self.verify(second.data["challenge_id"], new_code).status_code, 201)

    # --- step 2 ---------------------------------------------------------------------------------------------
    def test_the_right_code_creates_the_customer_account(self):
        r, code = self.signup()
        with mock.patch("users.views.send_account_email") as welcome:
            done = self.verify(r.data["challenge_id"], code)
        self.assertEqual(done.status_code, 201)
        self.assertEqual(done.data["user"]["email"], "ria@x.com")
        self.assertEqual(done.data["user"]["role"], "customer")
        self.assertNotIn("access", done.data)  # they still sign in the normal way
        welcome.assert_called_once()
        user = User.objects.get(email="ria@x.com")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(PendingRegistration.objects.exists())
        self.assertFalse(SellerProfile.objects.filter(user=user).exists())

    def test_a_verified_seller_gets_a_pending_profile_and_admins_are_told(self):
        admin = User.objects.create_user("boss@x.com", PASSWORD, name="Boss", role=Role.ADMIN)
        r, code = self.signup(role="seller", email="shop@x.com")
        self.assertFalse(SellerProfile.objects.exists())  # nothing yet
        done = self.verify(r.data["challenge_id"], code)
        self.assertEqual(done.status_code, 201)
        self.assertEqual(done.data["user"]["seller_status"], "pending")
        self.assertEqual(SellerProfile.objects.get(user__email="shop@x.com").status, SellerStatus.PENDING)
        self.assertTrue(CustomerNotification.objects.filter(user=admin, title="New seller application").exists())

    def test_a_code_works_only_once(self):
        r, code = self.signup()
        self.assertEqual(self.verify(r.data["challenge_id"], code).status_code, 201)
        self.assertEqual(self.verify(r.data["challenge_id"], code).status_code, 400)
        self.assertEqual(User.objects.filter(email="ria@x.com").count(), 1)

    def test_a_wrong_code_is_refused_and_five_wrong_codes_cancel_the_signup(self):
        r, code = self.signup()
        wrong = "000000" if code != "000000" else "111111"
        first = self.verify(r.data["challenge_id"], wrong)
        self.assertEqual(first.status_code, 400)
        self.assertEqual(first.data["attempts_remaining"], 4)
        for _ in range(4):
            last = self.verify(r.data["challenge_id"], wrong)
        self.assertEqual(last.status_code, 429)
        self.assertFalse(PendingRegistration.objects.exists())
        self.assertEqual(self.verify(r.data["challenge_id"], code).status_code, 400)  # even the right code is now useless
        self.assertFalse(User.objects.filter(email="ria@x.com").exists())

    def test_an_expired_code_is_refused_and_creates_nothing(self):
        r, code = self.signup()
        PendingRegistration.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        done = self.verify(r.data["challenge_id"], code)
        self.assertEqual(done.status_code, 400)
        self.assertFalse(User.objects.filter(email="ria@x.com").exists())

    def test_unknown_challenge_and_malformed_code(self):
        r, code = self.signup()
        self.assertEqual(self.verify("11111111-1111-1111-1111-111111111111", code).status_code, 400)
        self.assertEqual(self.verify(r.data["challenge_id"], "12ab").status_code, 400)
        self.assertEqual(self.client.post(VERIFY_URL, {}, format="json").status_code, 400)
        self.assertFalse(User.objects.exists())

    def test_if_someone_took_the_email_in_the_meantime_the_signup_is_refused(self):
        r, code = self.signup()
        User.objects.create_user("ria@x.com", PASSWORD, name="Taken", role=Role.CUSTOMER)
        done = self.verify(r.data["challenge_id"], code)
        self.assertEqual(done.status_code, 409)
        self.assertEqual(User.objects.get(email="ria@x.com").name, "Taken")
        self.assertFalse(PendingRegistration.objects.exists())

    # --- resend ---------------------------------------------------------------------------------------------
    def test_resend_waits_for_the_cooldown(self):
        r, code = self.signup()
        again = self.client.post(RESEND_URL, {"challenge_id": r.data["challenge_id"]}, format="json")
        self.assertEqual(again.status_code, 429)
        self.assertIn("retry_after", again.data)

    def test_resend_sends_a_new_code_and_the_old_one_stops_working(self):
        r, old_code = self.signup()
        PendingRegistration.objects.update(last_sent_at=timezone.now() - timedelta(seconds=120))
        with mock.patch("users.views.send_registration_otp_email") as send:
            again = self.client.post(RESEND_URL, {"challenge_id": r.data["challenge_id"]}, format="json")
        self.assertEqual(again.status_code, 200)
        new_code = send.call_args.args[2]
        if new_code != old_code:
            self.assertEqual(self.verify(r.data["challenge_id"], old_code).status_code, 400)
        self.assertEqual(self.verify(r.data["challenge_id"], new_code).status_code, 201)

    def test_resend_for_an_unknown_or_expired_signup_is_refused(self):
        self.assertEqual(self.client.post(RESEND_URL, {"challenge_id": "11111111-1111-1111-1111-111111111111"}, format="json").status_code, 400)
        r, _ = self.signup()
        PendingRegistration.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.post(RESEND_URL, {"challenge_id": r.data["challenge_id"]}, format="json").status_code, 400)

    def test_resends_are_capped(self):
        r, _ = self.signup()
        for _ in range(5):
            PendingRegistration.objects.update(last_sent_at=timezone.now() - timedelta(seconds=120))
            with mock.patch("users.views.send_registration_otp_email"):
                ok = self.client.post(RESEND_URL, {"challenge_id": r.data["challenge_id"]}, format="json")
            self.assertEqual(ok.status_code, 200)
        PendingRegistration.objects.update(last_sent_at=timezone.now() - timedelta(seconds=120))
        capped = self.client.post(RESEND_URL, {"challenge_id": r.data["challenge_id"]}, format="json")
        self.assertEqual(capped.status_code, 429)
        self.assertFalse(PendingRegistration.objects.exists())
