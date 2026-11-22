"""Google reCAPTCHA v2 server-side verification."""
from __future__ import annotations

import logging
from typing import Any

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

SITEVERIFY_URL = "https://www.google.com/recaptcha/api/siteverify"
REQUEST_TIMEOUT = 8


def recaptcha_configured() -> bool:
    return bool(getattr(settings, "RECAPTCHA_SECRET_KEY", "") or "")


def verify_recaptcha(token: str | None, remote_ip: str | None = None) -> tuple[bool, str]:
    """
    Verify a reCAPTCHA v2 response token with Google.

    Returns (ok, error_message). error_message is empty when ok is True.
    """
    secret = getattr(settings, "RECAPTCHA_SECRET_KEY", "") or ""
    # No secret configured: allowed through only for local development (DEBUG) and automated test runs, so the
    # rest of auth keeps working. In production a missing secret fails closed, and when a secret IS set the
    # CAPTCHA is always required.
    if not secret:
        if getattr(settings, "DEBUG", False) or getattr(settings, "TESTING", False):
            logger.warning("reCAPTCHA secret not configured - skipping verification (development/test only).")
            return True, ""
        return False, "Human verification is not configured on the server."

    token = (token or "").strip()
    if not token:
        return False, "Please complete the 'I'm not a robot' verification."

    payload: dict[str, Any] = {"secret": secret, "response": token}
    if remote_ip:
        payload["remoteip"] = remote_ip

    try:
        response = requests.post(SITEVERIFY_URL, data=payload, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        logger.exception("reCAPTCHA siteverify request failed: %s", exc)
        return False, "Could not verify the CAPTCHA right now. Please try again."
    except ValueError:
        return False, "Invalid response from CAPTCHA provider. Please try again."

    if data.get("success") is True:
        return True, ""

    errors = data.get("error-codes") or []
    logger.info("reCAPTCHA failed: %s", errors)
    if "timeout-or-duplicate" in errors:
        return False, "CAPTCHA expired or already used. Please verify again."
    if "invalid-input-response" in errors:
        return False, "CAPTCHA response was invalid. Please verify again."
    return False, "CAPTCHA verification failed. Please try again."
