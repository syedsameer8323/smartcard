"""Test helper: sign up through the real two-step flow (request the emailed code, then enter it)."""
from unittest import mock

REGISTER_URL = "/api/auth/register/"
VERIFY_URL = "/api/auth/register/verify/"


def request_signup(client, body):
    """Step 1. Returns (response, the code that would have been emailed, or None if no email was sent)."""
    with mock.patch("users.views.send_registration_otp_email") as send:
        response = client.post(REGISTER_URL, body, format="json")
    return response, (send.call_args.args[2] if send.called else None)


def register_and_verify(client, body):
    """Both steps. Returns the verify response (201 and the new user when it worked)."""
    first, code = request_signup(client, body)
    assert first.status_code == 200, (first.status_code, first.data)
    return client.post(VERIFY_URL, {"challenge_id": first.data["challenge_id"], "code": code}, format="json")
