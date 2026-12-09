import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def snapshot_commission(apps, schema_editor):
    """Existing items get their seller's current rate: the best we know for orders placed before this change."""
    OrderItem = apps.get_model("shop", "OrderItem")
    SellerProfile = apps.get_model("users", "SellerProfile")
    for profile in SellerProfile.objects.all().only("user_id", "commission_rate"):
        OrderItem.objects.filter(seller_id=profile.user_id, commission_rate__isnull=True).update(commission_rate=profile.commission_rate)


class Migration(migrations.Migration):
    dependencies = [
        ("shop", "0014_variants_returns_notifications"),
        ("users", "0003_sellerprofile_auditlog"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField("orderitem", "commission_rate", models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
        migrations.CreateModel(
            name="Refund",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("cancellation", "Order cancellation"), ("return", "Return"), ("late_payment", "Payment received for a cancelled order")], max_length=14)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=12)),
                ("status", models.CharField(choices=[("queued", "Queued"), ("sending", "Sending to gateway"), ("processed", "Accepted by gateway"), ("failed", "Failed, will retry"), ("needs_attention", "Needs attention")], db_index=True, default="queued", max_length=16)),
                ("payment_id", models.CharField(blank=True, max_length=120)),
                ("gateway_refund_id", models.CharField(blank=True, max_length=120)),
                ("simulated", models.BooleanField(default=False)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("last_error", models.CharField(blank=True, max_length=300)),
                ("next_attempt_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                ("items", models.ManyToManyField(blank=True, related_name="refunds", to="shop.orderitem")),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="refunds", to="shop.order")),
                ("return_request", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="refunds", to="shop.returnrequest")),
            ],
            options={"ordering": ["-created_at", "-id"], "indexes": [models.Index(fields=["status", "next_attempt_at"], name="shop_refund_status_c475a0_idx")]},
        ),
        migrations.CreateModel(
            name="WebhookEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_id", models.CharField(max_length=120, unique=True)),
                ("event", models.CharField(max_length=60)),
                ("outcome", models.CharField(blank=True, max_length=40)),
                ("error", models.CharField(blank=True, max_length=300)),
                ("received_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["-received_at", "-id"]},
        ),
        migrations.CreateModel(
            name="JobRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(db_index=True, max_length=60)),
                ("started_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("ok", models.BooleanField(default=True)),
                ("summary", models.CharField(blank=True, max_length=300)),
            ],
            options={"ordering": ["-started_at", "-id"]},
        ),
        migrations.RunPython(snapshot_commission, migrations.RunPython.noop),
    ]
