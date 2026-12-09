from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0015_refunds_webhooks_jobs_commission")]

    operations = [
        migrations.AddField("refund", "method", models.CharField(default="gateway", max_length=8)),
        migrations.AddField("refund", "payout_method", models.CharField(blank=True, max_length=8)),
        migrations.AddField("refund", "payout_details", models.CharField(blank=True, max_length=200)),
        migrations.AddField("refund", "reminded_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("returnrequest", "payout_method", models.CharField(blank=True, max_length=8)),
        migrations.AddField("returnrequest", "payout_details", models.CharField(blank=True, max_length=200)),
        migrations.AlterField(
            "refund", "status",
            models.CharField(choices=[("queued", "Queued"), ("sending", "Sending to gateway"), ("processed", "Accepted by gateway"), ("failed", "Failed, will retry"),
                                      ("needs_attention", "Needs attention"), ("awaiting_details", "Waiting for the customer's UPI or bank details"),
                                      ("to_pay", "Ready to pay")], db_index=True, default="queued", max_length=16),
        ),
    ]
