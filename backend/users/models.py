import uuid
from decimal import Decimal

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone


# Orders, return requests and payouts must outlive an account (sellers' accounting depends on them), so when a
# person deletes their account those records move to this one inactive placeholder with all personal details removed.
DELETED_USER_EMAIL = "deleted-user@smartcart.invalid"


class Role(models.TextChoices):
    CUSTOMER = "customer", "Customer"
    SELLER = "seller", "Seller"
    ADMIN = "admin", "Admin"
    DELIVERY = "delivery", "Delivery partner"


# Roles anyone may pick on the public registration form. ADMIN is deliberately absent.
PUBLIC_ROLES = (Role.CUSTOMER, Role.SELLER)


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("role", Role.CUSTOMER)
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.update(role=Role.ADMIN, is_staff=True, is_superuser=True)
        return self._create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Auth foundation. Future apps (cart, orders, ...) should FK to settings.AUTH_USER_MODEL."""

    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.CUSTOMER, db_index=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    # Profile photo (a Cloudinary URL). Blank = show the person's initials instead.
    avatar_url = models.URLField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]
    objects = UserManager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.email


class LoginOTPChallenge(models.Model):
    """Short-lived, one-use email OTP challenge for the second login factor."""

    challenge_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="login_otp_challenges")
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    last_sent_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveSmallIntegerField(default=0)
    resend_count = models.PositiveSmallIntegerField(default=0)
    is_used = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_used", "expires_at"]),
        ]

    def __str__(self):
        return f"Login OTP for {self.user.email}"


class PendingRegistration(models.Model):
    """A sign-up waiting for its emailed code. No User exists until the email is verified.

    Holds only a hash of the password and a hash of the code. Expired rows are purged on the next sign-up.
    """

    challenge_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    email = models.EmailField(db_index=True)
    name = models.CharField(max_length=150)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.CUSTOMER)
    password_hash = models.CharField(max_length=128)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    last_sent_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveSmallIntegerField(default=0)
    resend_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Pending sign-up for {self.email}"


class SellerStatus(models.TextChoices):
    PENDING = "pending", "Pending approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    SUSPENDED = "suspended", "Suspended"


class SellerProfile(models.Model):
    """Marketplace standing of a seller. Only approved sellers' products appear on the storefront."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="seller_profile")
    store_name = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=10, choices=SellerStatus.choices, default=SellerStatus.PENDING, db_index=True)
    # Platform commission (%) used by the finance reports later. 10% is a placeholder default.
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("10.00"))
    status_reason = models.CharField(max_length=300, blank=True)
    # Where delivery partners collect parcels. Copied onto each Shipment as a snapshot.
    pickup_address = models.CharField(max_length=300, blank=True)
    pickup_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    pickup_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.store_name or self.user.email} ({self.status})"


class AuditLog(models.Model):
    """Append-only record of sensitive actions (admin changes, approvals, refunds ...)."""

    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries")
    action = models.CharField(max_length=60, db_index=True)
    target_type = models.CharField(max_length=40, blank=True)
    target_id = models.CharField(max_length=40, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["target_type", "target_id"], name="users_audit_target_idx")]

    def __str__(self):
        return f"{self.action} by {self.actor_id} at {self.created_at:%Y-%m-%d %H:%M}"


class UserActivity(models.Model):
    """A person's own account history: sign-ins, security changes, orders, support. Shown to them on the Activity page.

    Different from AuditLog, which is the admin-only record of sensitive staff actions.
    """

    class Kind(models.TextChoices):
        SECURITY = "security", "Sign-in & security"
        ACCOUNT = "account", "Profile & account"
        ORDER = "order", "Orders & returns"
        SUPPORT = "support", "Support"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="activity")
    kind = models.CharField(max_length=10, choices=Kind.choices, db_index=True)
    action = models.CharField(max_length=40)  # short code, e.g. "login", "password.changed"
    description = models.CharField(max_length=200)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    device = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "-created_at"], name="users_activity_user_idx")]

    def __str__(self):
        return f"{self.user_id}: {self.action}"


class DeletedAccount(models.Model):
    """What admins can see after someone deletes their account. Deliberately minimal: no name, only a masked email."""

    role = models.CharField(max_length=10, choices=Role.choices, db_index=True)
    email_masked = models.CharField(max_length=120)
    joined_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(auto_now_add=True, db_index=True)
    reason = models.CharField(max_length=20, blank=True)       # one of deletion.REASONS
    feedback = models.CharField(max_length=300, blank=True)    # optional free text from the person
    orders_kept = models.PositiveIntegerField(default=0)       # orders kept (anonymised) for the sellers' records
    products_removed = models.PositiveIntegerField(default=0)  # a seller's listings that were removed with the account

    class Meta:
        ordering = ["-deleted_at", "-id"]

    def __str__(self):
        return f"{self.role} {self.email_masked} deleted {self.deleted_at:%Y-%m-%d}"


class TrustedDevice(models.Model):
    """A phone a delivery partner chose to "remember": it can sign in without the emailed code until it expires.

    Only a hash of the secret token is stored. Changing or resetting the password removes every trusted device.
    """

    LIFETIME_DAYS = 30

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="trusted_devices")
    token_hash = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at"]
