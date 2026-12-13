from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from .models import Role, User

LOGIN = "/api/auth/login/"
REGISTER = "/api/auth/register/"
PASSWORD = "Str0ng!Pass#99"
GOOGLE_OK = {"success": True}


def google(payload):
    """Pretend to be Google's siteverify endpoint."""
    response = mock.Mock()
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return mock.patch("users.captcha.requests.post", return_value=response)


@override_settings(RECAPTCHA_SECRET_KEY="test-secret")
class CaptchaEnforcedTests(APITestCase):
    def setUp(self):
        cache.clear()  # login/register are rate limited; keep these tests from using up other tests' allowance
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user("c@x.com", PASSWORD, name="C", role=Role.CUSTOMER)
        self.register_body = {"name": "New", "email": "new@x.com", "password": PASSWORD, "confirm_password": PASSWORD, "role": "customer"}

    def test_login_without_token_is_blocked(self):
        r = self.client.post(LOGIN, {"email": "c@x.com", "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("not a robot", r.data["message"])

    def test_register_without_token_is_blocked_and_creates_nothing(self):
        r = self.client.post(REGISTER, self.register_body, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(User.objects.filter(email="new@x.com").exists())

    def test_login_and_register_with_valid_token_continue(self):
        with google(GOOGLE_OK) as post:
            r = self.client.post(LOGIN, {"email": "c@x.com", "password": PASSWORD, "recaptcha_token": "tok"}, format="json")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.data["otp_required"])
            self.assertEqual(post.call_args.kwargs["data"]["response"], "tok")
            self.assertEqual(post.call_args.kwargs["data"]["secret"], "test-secret")
            r = self.client.post(REGISTER, {**self.register_body, "recaptcha_token": "tok"}, format="json")
            self.assertEqual(r.status_code, 200)  # step 1 of sign-up passed the CAPTCHA and emailed a code
            self.assertTrue(r.data["verification_required"])

    def test_rejected_token_is_blocked(self):
        with google({"success": False, "error-codes": ["timeout-or-duplicate"]}):
            r = self.client.post(LOGIN, {"email": "c@x.com", "password": PASSWORD, "recaptcha_token": "old"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already used", r.data["message"])

    def test_google_outage_blocks_instead_of_letting_bots_through(self):
        import requests
        with mock.patch("users.captcha.requests.post", side_effect=requests.ConnectionError("down")):
            r = self.client.post(LOGIN, {"email": "c@x.com", "password": PASSWORD, "recaptcha_token": "tok"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_wrong_password_still_reports_wrong_password_after_captcha(self):
        with google(GOOGLE_OK):
            r = self.client.post(LOGIN, {"email": "c@x.com", "password": "nope", "recaptcha_token": "tok"}, format="json")
        self.assertEqual(r.status_code, 401)


class CaptchaNotConfiguredTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        User.objects.create_user("c@x.com", PASSWORD, name="C", role=Role.CUSTOMER)

    @override_settings(RECAPTCHA_SECRET_KEY="", TESTING=True)
    def test_skipped_in_test_runs_without_a_secret(self):
        r = self.client.post(LOGIN, {"email": "c@x.com", "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200)

    @override_settings(RECAPTCHA_SECRET_KEY="", TESTING=False, DEBUG=False)
    def test_production_without_a_secret_fails_closed(self):
        r = self.client.post(LOGIN, {"email": "c@x.com", "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("not configured", r.data["message"])
