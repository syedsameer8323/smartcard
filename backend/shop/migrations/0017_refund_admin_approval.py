from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0016_cod_refunds"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.AddField("refund", "approved_by", models.ForeignKey(blank=True, null=True, on_delete=models.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.AddField("refund", "approved_at", models.DateTimeField(blank=True, null=True)),
        migrations.AlterField(
            "refund", "status",
            models.CharField(choices=[("queued", "Queued"), ("sending", "Sending to gateway"), ("processed", "Accepted by gateway"), ("failed", "Failed, will retry"),
                                      ("needs_attention", "Needs attention"), ("awaiting_details", "Waiting for the customer's UPI or bank details"),
                                      ("to_pay", "Ready to pay"), ("awaiting_admin", "Waiting for admin approval")], db_index=True, default="queued", max_length=16),
        ),
    ]
