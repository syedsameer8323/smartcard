# this is responsible for handling the business logic for user authentication, registration, and password management in the backend of the e-commerce application

import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import update_last_login
from django.contrib.auth.tokens import default_token_generator
from config.mailer import send_email
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
import cloudinary
import cloudinary.uploader
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from config.exports import export_response

from .activity import record_activity
from .trusted import forget_devices, issue_device_token, valid_device
from .deletion import REASONS, delete_account, deletion_blockers, removal_summary
from .audit import client_ip
from .captcha import verify_recaptcha
from .models import LoginOTPChallenge, PendingRegistration, Role, SellerProfile, SellerStatus, User, UserActivity
from .serializers import (
    ForgotPasswordSerializer,
    LoginSerializer,
    LogoutSerializer,
    OTPResendSerializer,
    OTPVerifySerializer,
    RegisterSerializer,
    ResetPasswordSerializer,
    UserSerializer,
)

logger = logging.getLogger(__name__)

def _after_password_change(user):
    """A new password ends every remembered device and clears a delivery partner's "set a new password" flag."""
    forget_devices(user)
    if user.role == Role.DELIVERY:
        from delivery.models import DeliveryPartner
        DeliveryPartner.objects.filter(user=user).update(must_change_password=False)


def _notify_admins_safely(title, message, link):
    """Tell every admin (best effort: a notification problem must never break registration)."""
    try:
        from shop.notifications import notify_admins
        notify_admins("info", title, message, link)
    except Exception:  # noqa: BLE001
        logger.exception("Could not notify admins: %s", title)


OTP_LENGTH = 6
OTP_LIFETIME_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_MAX_RESENDS = 5


class PublicThrottledView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]


def send_account_email(user):
    try:
        send_email(user.email, "Welcome to SmartCart", sync=True, heading="Welcome to SmartCart", name=(user.name or "").split(" ")[0], badge="Welcome",
                   tone="success", paragraphs=["Thank you for creating your SmartCart account. Your account has been created successfully.",
                                               "Good finds and smarter choices are waiting for you."],
                   note="If you did not create this account, please contact our support team.", note_tone="warning", button=("Start shopping", "/"),
                   footer_reason="You are receiving this email because an account was created with this address.")
    except Exception:
        # Account creation should not be undone because an email provider is temporarily unavailable.
        logger.exception("Could not send SmartCart registration email to user id=%s", user.pk)


def send_login_notification(user):
    try:
        send_email(user.email, "New sign-in to your SmartCart account", sync=True, heading="New sign-in to your account",
                   name=(user.name or "").split(" ")[0], badge="Security", tone="warning",
                   paragraphs=["Your SmartCart account was just signed in to after email verification."],
                   note="If this wasn't you, reset your password immediately and contact support.", note_tone="danger",
                   button=("Reset my password", "/forgot-password"), footer_reason="You are receiving this email as a security alert for your SmartCart account.")
    except Exception:
        # Do not turn a completed login into a failure if notification email is temporarily unavailable.
        logger.exception("Could not send SmartCart login notification to user id=%s", user.pk)


def send_otp_email(user, code):
    send_email(user.email, "Your SmartCart sign-in verification code", sync=True, heading="Your sign-in code", name=(user.name or "").split(" ")[0],
               badge="Security", tone="info", code=code, code_label="Verification code",
               paragraphs=["Use this code to finish signing in to SmartCart.", f"It expires in {OTP_LIFETIME_MINUTES} minutes and can be used only once."],
               note="Do not share this code with anyone. If you did not try to sign in, you can ignore this email and consider changing your password.",
               note_tone="warning", preheader=f"Your SmartCart verification code is {code}",
               footer_reason="You are receiving this email because someone tried to sign in to your SmartCart account.")


def create_otp_challenge(user):
    code = f"{secrets.randbelow(10 ** OTP_LENGTH):0{OTP_LENGTH}d}"
    now = timezone.now()
    # Invalidate outstanding challenges so only the latest code can be used.
    LoginOTPChallenge.objects.filter(user=user, is_used=False).update(is_used=True)
    challenge = LoginOTPChallenge.objects.create(
        user=user,
        code_hash=make_password(code),
        expires_at=now + timedelta(minutes=OTP_LIFETIME_MINUTES),
        last_sent_at=now,
    )
    return challenge, code


def issue_tokens(user):
    update_last_login(None, user)
    refresh = RefreshToken.for_user(user)
    refresh["role"] = user.role
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
        "user": UserSerializer(user).data,
    }


def captcha_error_response(request):
    """None when the reCAPTCHA token is valid; otherwise a 400 response the view should return immediately."""
    ok, message = verify_recaptcha(request.data.get("recaptcha_token"), client_ip(request))
    if ok:
        return None
    return Response({"message": message}, status=status.HTTP_400_BAD_REQUEST)


def _new_code():
    return f"{secrets.randbelow(10 ** OTP_LENGTH):0{OTP_LENGTH}d}"


def send_registration_otp_email(name, email, code):
    send_email(email, "Verify your email to create your SmartCart account", sync=True, heading="Verify your email", name=(name or "").split(" ")[0],
               badge="Welcome", tone="info", code=code, code_label="Verification code",
               paragraphs=["Enter this code on SmartCart to finish creating your account.",
                           f"It expires in {OTP_LIFETIME_MINUTES} minutes and can be used only once. Your account is created only after you enter it."],
               note="Do not share this code with anyone. If you did not try to sign up, you can ignore this email and no account will be created.",
               note_tone="warning", preheader=f"Your SmartCart verification code is {code}",
               footer_reason="You are receiving this email because someone used this address to sign up for SmartCart.")


def _create_user_from_pending(pending):
    """Create the real account from a verified sign-up (the password was already hashed when the code was sent)."""
    with transaction.atomic():
        user = User(email=pending.email.strip().lower(), name=pending.name, role=pending.role, password=pending.password_hash)
        user.save()
        if user.role == Role.SELLER:
            SellerProfile.objects.create(user=user, store_name=user.name, status=SellerStatus.PENDING)
    return user


class RegisterView(PublicThrottledView):
    """Step 1 of sign-up: validate the form and email a code. No account exists until the code is verified."""

    throttle_scope = "register"

    def post(self, request):
        blocked = captcha_error_response(request)
        if blocked:
            return blocked

        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        now = timezone.now()
        PendingRegistration.objects.filter(expires_at__lte=now).delete()
        # Signing up again with the same email replaces the earlier unverified attempt.
        PendingRegistration.objects.filter(email__iexact=data["email"]).delete()

        code = _new_code()
        pending = PendingRegistration.objects.create(
            email=data["email"],
            name=data["name"].strip(),
            role=data["role"],
            password_hash=make_password(data["password"]),
            code_hash=make_password(code),
            expires_at=now + timedelta(minutes=OTP_LIFETIME_MINUTES),
            last_sent_at=now,
        )
        try:
            send_registration_otp_email(pending.name, pending.email, code)
        except Exception:
            logger.exception("Could not send SmartCart sign-up verification code to %s", _mask_email(pending.email))
            pending.delete()
            return Response(
                {"message": "We could not send a verification code. Please try again shortly."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(
            {
                "message": "Verification code sent to your email. Enter it to finish creating your account.",
                "verification_required": True,
                "challenge_id": str(pending.challenge_id),
                "email_hint": _mask_email(pending.email),
                "expires_in": OTP_LIFETIME_MINUTES * 60,
            },
            status=status.HTTP_200_OK,
        )


class VerifyRegistrationView(PublicThrottledView):
    """Step 2 of sign-up: the right code creates the account. The person then signs in as usual."""

    throttle_scope = "register_verify"

    def post(self, request):
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        pending = PendingRegistration.objects.filter(challenge_id=data["challenge_id"]).first()
        if pending is None:
            return Response(
                {"message": "This verification request is invalid or has expired. Sign up again."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if pending.expires_at <= timezone.now():
            pending.delete()
            return Response(
                {"message": "Your code has expired. Request a new code or sign up again."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if pending.attempts >= OTP_MAX_ATTEMPTS:
            pending.delete()
            return Response(
                {"message": "Too many incorrect codes. Sign up again to request a new code."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        if not check_password(data["code"], pending.code_hash):
            pending.attempts += 1
            remaining = max(0, OTP_MAX_ATTEMPTS - pending.attempts)
            if remaining == 0:
                pending.delete()
                return Response(
                    {"message": "Too many incorrect codes. Sign up again to request a new code.", "attempts_remaining": 0},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            pending.save(update_fields=["attempts"])
            return Response(
                {"message": "The verification code is incorrect.", "attempts_remaining": remaining},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if User.objects.filter(email__iexact=pending.email).exists():
            pending.delete()
            return Response({"message": "An account with this email already exists."}, status=status.HTTP_409_CONFLICT)
        try:
            user = _create_user_from_pending(pending)
        except IntegrityError:
            pending.delete()
            return Response({"message": "An account with this email already exists."}, status=status.HTTP_409_CONFLICT)
        pending.delete()

        send_account_email(user)
        record_activity(user, UserActivity.Kind.ACCOUNT, "register", f"Created your {user.get_role_display().lower()} account", request)
        if user.role == Role.SELLER:
            _notify_admins_safely("New seller application", f"{user.name} ({user.email}) applied to sell on SmartCart.", "/admin/sellers")
        return Response(
            {
                "message": "Email verified and account created successfully. You can now sign in.",
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class ResendRegistrationOTPView(PublicThrottledView):
    throttle_scope = "register_resend"

    def post(self, request):
        serializer = OTPResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        pending = PendingRegistration.objects.filter(challenge_id=serializer.validated_data["challenge_id"]).first()
        if pending is None:
            return Response(
                {"message": "This verification request is invalid or has expired. Sign up again."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        now = timezone.now()
        if pending.expires_at <= now:
            pending.delete()
            return Response(
                {"message": "This verification request has expired. Sign up again."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        seconds_since_send = (now - pending.last_sent_at).total_seconds()
        if seconds_since_send < OTP_RESEND_COOLDOWN_SECONDS:
            wait = int(OTP_RESEND_COOLDOWN_SECONDS - seconds_since_send)
            return Response(
                {"message": f"Please wait {wait} seconds before requesting another code.", "retry_after": wait},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        if pending.resend_count >= OTP_MAX_RESENDS:
            pending.delete()
            return Response(
                {"message": "You have requested too many codes. Sign up again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        code = _new_code()
        pending.code_hash = make_password(code)
        pending.created_at = now
        pending.expires_at = now + timedelta(minutes=OTP_LIFETIME_MINUTES)
        pending.last_sent_at = now
        pending.attempts = 0
        pending.resend_count += 1
        pending.save(update_fields=["code_hash", "created_at", "expires_at", "last_sent_at", "attempts", "resend_count"])
        try:
            send_registration_otp_email(pending.name, pending.email, code)
        except Exception:
            logger.exception("Could not resend SmartCart sign-up verification code to %s", _mask_email(pending.email))
            pending.delete()
            return Response(
                {"message": "We could not send a new code. Please sign up again shortly."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(
            {"message": "A new verification code has been sent.", "expires_in": OTP_LIFETIME_MINUTES * 60},
            status=status.HTTP_200_OK,
        )


class LoginView(PublicThrottledView):
    throttle_scope = "login"

    def post(self, request):
        blocked = captcha_error_response(request)
        if blocked:
            return blocked

        serializer = LoginSerializer(data=request.data, context={"request": request})
        if not serializer.is_valid():
            if "non_field_errors" in serializer.errors:
                return Response(
                    {"message": "Email or password is incorrect."},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
            return Response(
                {"message": "Please correct the highlighted fields.", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = serializer.validated_data["user"]
                # --- TEMPORARY (testing): admin signs in without the emailed code ---
        if user.role == Role.ADMIN:
            payload = issue_tokens(user)
            record_activity(user, UserActivity.Kind.SECURITY, "login", "Signed in without a code (testing)", request)
            return Response({"message": "Login successful.", "otp_required": False, **payload}, status=status.HTTP_200_OK)
        # --- END TEMPORARY ---
        # A delivery partner's remembered phone skips the emailed code (password still required).
        if valid_device(user, request.data.get("device_token")):
            payload = issue_tokens(user)
            record_activity(user, UserActivity.Kind.SECURITY, "login", "Signed in on a trusted device", request)
            return Response({"message": "Login successful.", "otp_required": False, **payload}, status=status.HTTP_200_OK)
        challenge, code = create_otp_challenge(user)
        try:
            send_otp_email(user, code)
        except Exception:
            logger.exception("Could not send SmartCart login OTP to user id=%s", user.pk)
            challenge.delete()
            return Response(
                {"message": "We could not send a verification code. Please try signing in again shortly."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # No JWT is issued until the OTP has been verified.
        return Response(
            {
                "message": "Verification code sent to your email.",
                "otp_required": True,
                "challenge_id": str(challenge.challenge_id),
                "email_hint": _mask_email(user.email),
                "expires_in": OTP_LIFETIME_MINUTES * 60,
            },
            status=status.HTTP_200_OK,
        )


def _mask_email(email):
    local, separator, domain = email.partition("@")
    if not separator:
        return "***"
    visible = local[:1] if local else ""
    return f"{visible}{'*' * max(2, len(local) - 1)}@{domain}"


class VerifyLoginOTPView(PublicThrottledView):
    throttle_scope = "otp_verify"

    def post(self, request):
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        challenge = LoginOTPChallenge.objects.select_related("user").filter(
            challenge_id=data["challenge_id"],
            is_used=False,
        ).first()

        if challenge is None:
            return Response(
                {"message": "This verification request is invalid or has expired. Sign in again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        if challenge.expires_at <= now:
            challenge.is_used = True
            challenge.save(update_fields=["is_used"])
            return Response(
                {"message": "Your code has expired. Request a new code or sign in again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if challenge.attempts >= OTP_MAX_ATTEMPTS:
            challenge.is_used = True
            challenge.save(update_fields=["is_used"])
            return Response(
                {"message": "Too many incorrect codes. Sign in again to request a new code."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        if not check_password(data["code"], challenge.code_hash):
            challenge.attempts += 1
            if challenge.attempts >= OTP_MAX_ATTEMPTS:
                challenge.is_used = True
            challenge.save(update_fields=["attempts", "is_used"])
            remaining = max(0, OTP_MAX_ATTEMPTS - challenge.attempts)
            return Response(
                {
                    "message": "The verification code is incorrect.",
                    "attempts_remaining": remaining,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        challenge.is_used = True
        challenge.save(update_fields=["is_used"])
        payload = issue_tokens(challenge.user)
        send_login_notification(challenge.user)
        record_activity(challenge.user, UserActivity.Kind.SECURITY, "login", "Signed in with email and verification code", request)
        if request.data.get("remember_device") is True:
            payload["device_token"] = issue_device_token(challenge.user, request)
        return Response({"message": "Login successful.", **payload}, status=status.HTTP_200_OK)


class ResendLoginOTPView(PublicThrottledView):
    throttle_scope = "otp_resend"

    def post(self, request):
        serializer = OTPResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        challenge_id = serializer.validated_data["challenge_id"]

        challenge = LoginOTPChallenge.objects.select_related("user").filter(
            challenge_id=challenge_id,
            is_used=False,
        ).first()
        if challenge is None:
            return Response(
                {"message": "This verification request is invalid or has expired. Sign in again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        if challenge.expires_at <= now:
            challenge.is_used = True
            challenge.save(update_fields=["is_used"])
            return Response(
                {"message": "This verification request has expired. Sign in again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        seconds_since_send = (now - challenge.last_sent_at).total_seconds()
        if seconds_since_send < OTP_RESEND_COOLDOWN_SECONDS:
            wait = int(OTP_RESEND_COOLDOWN_SECONDS - seconds_since_send)
            return Response(
                {"message": f"Please wait {wait} seconds before requesting another code.", "retry_after": wait},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        if challenge.resend_count >= OTP_MAX_RESENDS:
            challenge.is_used = True
            challenge.save(update_fields=["is_used"])
            return Response(
                {"message": "You have requested too many codes. Sign in again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        code = f"{secrets.randbelow(10 ** OTP_LENGTH):0{OTP_LENGTH}d}"
        challenge.code_hash = make_password(code)
        challenge.created_at = now
        challenge.expires_at = now + timedelta(minutes=OTP_LIFETIME_MINUTES)
        challenge.last_sent_at = now
        challenge.attempts = 0
        challenge.resend_count += 1
        challenge.save(update_fields=[
            "code_hash", "created_at", "expires_at", "last_sent_at", "attempts", "resend_count"
        ])

        try:
            send_otp_email(challenge.user, code)
        except Exception:
            logger.exception("Could not resend SmartCart login OTP to user id=%s", challenge.user_id)
            challenge.is_used = True
            challenge.save(update_fields=["is_used"])
            return Response(
                {"message": "We could not send a new code. Please sign in again shortly."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {"message": "A new verification code has been sent.", "expires_in": OTP_LIFETIME_MINUTES * 60},
            status=status.HTTP_200_OK,
        )


GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


def verify_google_id_token(credential):
    """Validate a Google ID token with Google and return its claims, or None if invalid."""
    client_id = getattr(settings, "GOOGLE_CLIENT_ID", "")
    if not client_id or not credential:
        return None
    url = f"{GOOGLE_TOKENINFO_URL}?{urllib.parse.urlencode({'id_token': credential})}"
    try:
        with urllib.request.urlopen(url, timeout=8) as response:
            claims = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, TimeoutError):
        return None
    if claims.get("aud") != client_id:
        return None
    if claims.get("iss") not in GOOGLE_ISSUERS:
        return None
    if str(claims.get("email_verified")).lower() != "true":
        return None
    if not claims.get("email"):
        return None
    return claims


GOOGLE_SIGNUP_ROLES = (Role.CUSTOMER.value, Role.SELLER.value)


class GoogleLoginView(PublicThrottledView):
    """'Continue with Google'. Google has already verified the email, so no OTP step is needed.

    An existing account always signs in with the role it already has. For an email with no account yet the client
    must say what to create (`intent`: "customer" or "seller"); without a valid intent nothing is created and the
    response is `needs_role`, so the app can ask the person once whether they want to shop or sell.
    """

    throttle_scope = "google_login"

    def post(self, request):
        if not getattr(settings, "GOOGLE_CLIENT_ID", ""):
            return Response(
                {"message": "Google sign-in is not configured on the server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        credential = request.data.get("credential")
        claims = verify_google_id_token(credential if isinstance(credential, str) else "")
        if claims is None:
            return Response(
                {"message": "We could not verify your Google account. Please try again."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        email = claims["email"].strip().lower()
        name = (claims.get("name") or email.split("@")[0])[:150]
        user = User.objects.filter(email__iexact=email).first()
        created = False

        if user is None:
            intent = request.data.get("intent")
            # Only the two public roles are ever accepted, exactly as written (never admin or delivery).
            if not isinstance(intent, str) or intent not in GOOGLE_SIGNUP_ROLES:
                return Response(
                    {"message": "Choose whether you want to shop or sell.", "needs_role": True, "name": name, "email": email},
                    status=status.HTTP_200_OK,
                )
            try:
                with transaction.atomic():
                    # No password is ever set: the account is Google-only until the user uses "Forgot password".
                    user = User.objects.create_user(email=email, password=None, name=name, role=intent)
                    if user.role == Role.SELLER:
                        SellerProfile.objects.create(user=user, store_name=user.name, status=SellerStatus.PENDING)
                created = True
            except IntegrityError:
                # Someone created this account a moment ago (double click): sign in to it instead.
                user = User.objects.filter(email__iexact=email).first()
                if user is None:
                    raise
        if not created:
            if not user.is_active:
                return Response(
                    {"message": "This account has been deactivated. Please contact support."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if user.role == Role.ADMIN:
                return Response(
                    {"message": "Administrator accounts must sign in with email, password and verification code."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if created:
            send_account_email(user)
            record_activity(user, UserActivity.Kind.ACCOUNT, "register", f"Created your {user.get_role_display().lower()} account with Google", request)
            if user.role == Role.SELLER:
                _notify_admins_safely("New seller application", f"{user.name} ({user.email}) applied to sell on SmartCart.", "/admin/sellers")
        payload = issue_tokens(user)
        record_activity(user, UserActivity.Kind.SECURITY, "login", "Signed in with Google", request)
        return Response({"message": "Login successful.", "created": created, **payload}, status=status.HTTP_200_OK)


class RefreshView(TokenRefreshView):
    authentication_classes = []
    permission_classes = [AllowAny]


class MeView(APIView):
    def get(self, request):
        return Response({"user": UserSerializer(request.user).data})

    def patch(self, request):
        """Edit the signed-in person's own display name (email and role are not editable here)."""
        name = " ".join(str(request.data.get("name", "")).split())
        if len(name) < 2:
            return Response({"message": "Please enter your name (at least 2 characters)."}, status=422)
        if len(name) > 100:
            return Response({"message": "Keep your name under 100 characters."}, status=422)
        if name != request.user.name:
            record_activity(request.user, UserActivity.Kind.ACCOUNT, "profile.name", f"Changed your name from {request.user.name} to {name}", request)
        request.user.name = name
        request.user.save(update_fields=["name"])
        return Response({"user": UserSerializer(request.user).data, "message": "Profile updated."})


MAX_AVATAR_BYTES = 5 * 1024 * 1024


def _looks_like_image(head: bytes) -> bool:
    """Check the file's real signature (JPEG / PNG / WebP), not just its name or declared type."""
    return (
        head.startswith(b"\xff\xd8\xff")
        or head.startswith(b"\x89PNG\r\n\x1a\n")
        or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
    )


class AvatarView(APIView):
    """POST a photo (multipart field `image`) to set your profile picture; DELETE to go back to initials. Every role."""

    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "image_upload"

    def post(self, request):
        file = request.FILES.get("image")
        if file is None:
            return Response({"message": "Please choose a photo to upload."}, status=400)
        if file.size > MAX_AVATAR_BYTES:
            return Response({"message": "That photo is too large. Please choose one under 5 MB."}, status=400)
        head = file.read(12)
        file.seek(0)
        if not _looks_like_image(head):
            return Response({"message": "Only JPG, PNG or WebP photos are allowed."}, status=400)
        if not cloudinary.config().cloud_name:
            logger.error("CLOUDINARY_URL is not configured")
            return Response({"message": "Photo uploads are not set up on the server yet."}, status=503)
        try:
            result = cloudinary.uploader.upload(
                file,
                folder="smartcart/avatars",
                resource_type="image",
                transformation=[{"width": 400, "height": 400, "crop": "fill", "gravity": "face"}, {"quality": "auto"}],
            )
        except Exception:
            logger.exception("Cloudinary avatar upload failed")
            return Response({"message": "Photo upload failed. Please try again."}, status=503)
        request.user.avatar_url = result["secure_url"]
        request.user.save(update_fields=["avatar_url", "updated_at"])
        record_activity(request.user, UserActivity.Kind.ACCOUNT, "profile.avatar", "Changed your profile photo", request)
        return Response({"user": UserSerializer(request.user).data, "message": "Profile photo updated."}, status=201)

    def delete(self, request):
        if request.user.avatar_url:
            request.user.avatar_url = ""
            request.user.save(update_fields=["avatar_url", "updated_at"])
            record_activity(request.user, UserActivity.Kind.ACCOUNT, "profile.avatar", "Removed your profile photo", request)
        return Response({"user": UserSerializer(request.user).data, "message": "Profile photo removed."})


class DeleteAccountView(APIView):
    """GET: can I delete my account, and what will happen?  POST: delete it for good (customers, sellers, delivery partners)."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_change"

    def get(self, request):
        blockers = deletion_blockers(request.user)
        return Response({
            "can_delete": not blockers, "blockers": blockers,
            "needs_password": request.user.has_usable_password(),
            "removed": removal_summary(request.user),
            "kept": ["Past orders stay on record for sellers' accounting, with your name, phone, address and email removed."],
            "reasons": [{"value": k, "label": v} for k, v in REASONS.items()],
        })

    def post(self, request):
        user = request.user
        if str(request.data.get("confirm", "")).strip() != "DELETE":
            return Response({"message": "Type DELETE to confirm."}, status=400)
        if user.has_usable_password() and not user.check_password(str(request.data.get("password", ""))):
            return Response({"message": "That password is not correct."}, status=400)
        try:
            delete_account(user, str(request.data.get("reason", "")), str(request.data.get("feedback", "")))
        except ValueError as exc:
            return Response({"message": "Your account can't be deleted yet.", "blockers": exc.args[0]}, status=409)
        return Response({"message": "Your account and personal data have been deleted."})


class ActivityPagination(PageNumberPagination):
    page_size = 15
    page_size_query_param = "page_size"
    max_page_size = 50


class ActivityListView(APIView):
    """The signed-in person's own history. ?kind=security|account|order|support, ?file_format=csv|xlsx|pdf to download it."""

    def get(self, request):
        qs = UserActivity.objects.filter(user=request.user)
        kind = request.query_params.get("kind", "")
        if kind in UserActivity.Kind.values:
            qs = qs.filter(kind=kind)
        if request.query_params.get("file_format"):
            rows = ((a.created_at, a.get_kind_display(), a.description, a.device, a.ip_address or "") for a in qs[:5000])
            return export_response(request, "my-activity", ["When", "Type", "What happened", "Device", "IP address"], rows, title="My activity history")
        paginator = ActivityPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        data = [{"id": a.id, "kind": a.kind, "action": a.action, "description": a.description, "device": a.device,
                 "ip_address": a.ip_address, "created_at": a.created_at.isoformat()} for a in page]
        return paginator.get_paginated_response(data)


class ChangePasswordView(APIView):
    """Signed-in users change their password. Accounts created with Google have none yet, so they may set one."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_change"

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError

        user = request.user
        current = str(request.data.get("current_password", ""))
        new = str(request.data.get("new_password", ""))
        if user.has_usable_password() and not user.check_password(current):
            return Response({"message": "Your current password is incorrect."}, status=422)
        if user.has_usable_password() and current == new:
            return Response({"message": "Choose a password different from your current one."}, status=422)
        try:
            validate_password(new, user)
        except DjangoValidationError as exc:
            return Response({"message": " ".join(exc.messages)}, status=422)
        user.set_password(new)
        user.save(update_fields=["password"])
        record_activity(user, UserActivity.Kind.SECURITY, "password.changed", "Changed your password", request)
        _after_password_change(user)
        return Response({"message": "Password changed. Other devices stay signed in until their session expires."})


class LogoutView(APIView):
    """Blacklists the refresh token so it cannot mint new access tokens."""

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data["refresh"]).blacklist()
        except TokenError:
            pass
        record_activity(request.user, UserActivity.Kind.SECURITY, "logout", "Signed out", request)
        return Response({"message": "Logged out successfully"})


class ForgotPasswordView(PublicThrottledView):
    throttle_scope = "password_reset"

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(email__iexact=serializer.validated_data["email"], is_active=True).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            link = f"{settings.FRONTEND_URL}/reset-password?uid={uid}&token={token}"
            try:
                send_email(user.email, "Reset your SmartCart password", sync=True, heading="Reset your password", name=(user.name or "").split(" ")[0],
                           badge="Security", tone="info", paragraphs=["We received a request to reset the password for your SmartCart account. Use the button below to choose a new one."],
                           note="If you did not ask for this, you can ignore this email. Your password will not change until you use the link.", note_tone="warning",
                           button=("Reset my password", link), footer_reason="You are receiving this email because a password reset was requested for your SmartCart account.")
            except Exception:
                logger.exception("Could not send password reset email to user id=%s", user.pk)
        return Response({"message": "If an account exists for that email, a reset link has been sent."})


class ResetPasswordView(PublicThrottledView):
    throttle_scope = "password_reset"

    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(data["uid"])))
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            user = None

        if user is None or not default_token_generator.check_token(user, data["token"]):
            return Response(
                {"message": "This reset link is invalid or has expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(data["password"])
        user.save(update_fields=["password", "updated_at"])
        LoginOTPChallenge.objects.filter(user=user, is_used=False).update(is_used=True)
        record_activity(user, UserActivity.Kind.SECURITY, "password.reset", "Reset your password using the emailed link", request)
        _after_password_change(user)
        return Response({"message": "Password updated. You can now sign in."})
