import os
import sys
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# =========================================================
# SECURITY AND ENVIRONMENT
# =========================================================

SECRET_KEY = os.environ["SECRET_KEY"]
JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", SECRET_KEY)

DEBUG = os.environ.get("DEBUG", "False").lower() == "true"

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

# =========================================================
# APPLICATIONS
# =========================================================

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "users",
    "catalog",
    "shop",
    "assistant",  
    "adminpanel",
    "delivery",
]

# =========================================================
# MIDDLEWARE
# =========================================================

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# =========================================================
# URLS AND APPLICATION SERVERS
# =========================================================

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# =========================================================
# TEMPLATES
# =========================================================

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# =========================================================
# DATABASE
# Supports the DATABASE_URL configured for local MySQL
# or Render PostgreSQL.
# =========================================================

DATABASE_URL = os.environ["DATABASE_URL"]

DATABASES = {
    "default": dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=60,
    )
}

# =========================================================
# USER MODEL
# =========================================================

AUTH_USER_MODEL = "users.User"

# =========================================================
# PASSWORD VALIDATION
# =========================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "NumericPasswordValidator"
        ),
    },
]

# =========================================================
# DJANGO REST FRAMEWORK
# =========================================================

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "EXCEPTION_HANDLER": "users.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_RATES": {
        "login": "10/min",
        "register": "20/hour",
        "register_verify": "30/hour",
        "register_resend": "10/hour",
        "password_reset": "5/hour",
        "otp_verify": "10/hour",
        "otp_resend": "5/hour",
        "image_upload": "60/hour",
        "google_login": "20/min",
        "assistant_chat": "30/min",       
        "assistant_chat_anon": "12/min",
        "delivery_ping": "30/min",
        "delivery_route": "60/min",
        "pincode_check": "120/min",
        "password_change": "10/hour",
        "bulk_import": "30/hour",
    },
}

# =========================================================
# JWT AUTHENTICATION
# =========================================================

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "SIGNING_KEY": JWT_SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# =========================================================
# CORS
# Configure CORS_ALLOWED_ORIGINS on Render with the
# deployed frontend's exact origin.
# =========================================================

CORS_ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.environ.get(
        "CORS_ALLOWED_ORIGINS", ""
    ).split(",")
    if origin.strip()
]

# =========================================================
# EMAIL CONFIGURATION
# =========================================================

EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
)

EMAIL_HOST = os.environ.get("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))

EMAIL_USE_TLS = (
    os.environ.get("EMAIL_USE_TLS", "True").lower() == "true"
)

EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")

DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    EMAIL_HOST_USER,
)

# Branded HTML emails (config/mailer.py).
# EMAIL_LOGO_URL: public address of the logo shown in emails. Defaults to <FRONTEND_URL>/email-logo.png, which only
#   works once the frontend is online (mail apps cannot reach http://localhost). To preview with a real logo locally,
#   set EMAIL_LOGO_URL to the deployed site's /email-logo.png.
# EMAIL_ASYNC: notification emails are sent in a background thread so pages stay fast (off while running tests).
# SUPPORT_EMAIL: optional address shown in the email footer.
EMAIL_LOGO_URL = os.environ.get("EMAIL_LOGO_URL", "").strip()
SUPPORT_EMAIL = os.environ.get("SUPPORT_EMAIL", "").strip()
EMAIL_ASYNC = os.environ.get("EMAIL_ASYNC", "true").lower() == "true" and "test" not in sys.argv

# =========================================================
# FRONTEND URL
# =========================================================

# Google Sign-In (OAuth client ID from Google Cloud Console; same value as VITE_GOOGLE_CLIENT_ID)
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")

def _is_local_host(url):
    host = url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
    return host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".local") or host.startswith(("192.168.", "10."))


def _public_https(url):
    """Links sent by email must be https on public sites: phones and mail apps refuse or break plain-http links."""
    url = (url or "").strip().rstrip("/")
    if url.startswith("http://") and not _is_local_host(url):
        url = "https://" + url[len("http://"):]
    return url


# Address of the website, used in emails (buttons, logo) and password-reset links. Set FRONTEND_URL on Render to the
# site's https address. If it is missing, the deployed site's origin from CORS_ALLOWED_ORIGINS is used instead of localhost.
# FRONTEND_URL is ONE address. If several are listed (comma separated, like CORS_ALLOWED_ORIGINS), the first is used.
FRONTEND_URL = _public_https(os.environ.get("FRONTEND_URL", "").split(",")[0])
if not FRONTEND_URL or (_is_local_host(FRONTEND_URL) and not DEBUG):
    FRONTEND_URL = next((_public_https(o) for o in CORS_ALLOWED_ORIGINS if not _is_local_host(o)), FRONTEND_URL or "http://localhost:5173")

# =========================================================
# RAZORPAY
# Keep payment configuration in environment variables.
# =========================================================

RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")

# =========================================================
# WEB PUSH
# =========================================================

VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_ADMIN_EMAIL = os.environ.get("VAPID_ADMIN_EMAIL", "")


# =========================================================
# AI SHOPPING ASSISTANT (OpenAI-compatible)
# Works with OpenAI, Groq, OpenRouter, Together, etc.
# Leave LLM_API_KEY empty to use the keyword + DB fallback.
# =========================================================

LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "")  # e.g. https://api.groq.com/openai/v1
LLM_MODEL = os.environ.get("LLM_MODEL", "llama-3.3-70b-versatile")

# =========================================================
# INTERNATIONALIZATION
# =========================================================

LANGUAGE_CODE = "en-us"
# When True, only products of admin-approved sellers are visible to customers.
# Sellers that existed before this feature were approved automatically by migration.
SELLER_APPROVAL_REQUIRED = os.environ.get("SELLER_APPROVAL_REQUIRED", "True").lower() == "true"

TIME_ZONE = "Asia/Kolkata"

USE_I18N = True
USE_TZ = True

# =========================================================
# STATIC FILES
# =========================================================

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {
        "BACKEND": (
            "django.core.files.storage.FileSystemStorage"
        ),
    },
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}

# =========================================================
# PRODUCTION SECURITY
# =========================================================

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if not DEBUG:
    SECURE_SSL_REDIRECT = (
        os.environ.get("SECURE_SSL_REDIRECT", "True").lower()
        == "true"
    )

    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# =========================================================
# DEFAULT PRIMARY KEY
# =========================================================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# =========================================================
# GOOGLE reCAPTCHA v2 (checkbox with image challenges)
# =========================================================
# The secret key stays on the server. See RECAPTCHA_SETUP.md.
RECAPTCHA_SITE_KEY = os.environ.get("RECAPTCHA_SITE_KEY", "")
RECAPTCHA_SECRET_KEY = os.environ.get("RECAPTCHA_SECRET_KEY", "")

# True while running `manage.py test`.
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
if TESTING:
    # Tests must never depend on your real key in .env or call Google. The CAPTCHA tests switch it on
    # explicitly with override_settings(RECAPTCHA_SECRET_KEY=...).
    RECAPTCHA_SECRET_KEY = ""


# =========================================================
# DELIVERY TRACKING
# =========================================================

# Lets a delivery partner replay a fake route so tracking can be demoed without walking.
# On by default only while DEBUG is on; set DELIVERY_ALLOW_SIMULATION=True to demo on a live deploy.
DELIVERY_ALLOW_SIMULATION = os.environ.get("DELIVERY_ALLOW_SIMULATION", str(DEBUG)).lower() == "true"
DELIVERY_OTP_MAX_ATTEMPTS = int(os.environ.get("DELIVERY_OTP_MAX_ATTEMPTS", "5"))

# Driving directions for delivery partners: any OSRM-compatible server. The public demo server is for testing only.
ROUTING_BASE_URL = os.environ.get("ROUTING_BASE_URL", "https://router.project-osrm.org")

# Address -> coordinates fallback for orders without a pinned map location (free OpenStreetMap Nominatim; light use only).
GEOCODER_BASE_URL = os.environ.get("GEOCODER_BASE_URL", "https://nominatim.openstreetmap.org")
GEOCODER_USER_AGENT = os.environ.get("GEOCODER_USER_AGENT", "SmartCart/1.0 (order delivery)")
GEOCODER_ENABLED = "test" not in sys.argv  # never call the real geocoder from the test suite
