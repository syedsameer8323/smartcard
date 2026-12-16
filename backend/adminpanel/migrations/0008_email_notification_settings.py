from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("adminpanel", "0007_refund_approval_setting")]

    operations = [
        migrations.AddField("platformsetting", "email_notifications_enabled", models.BooleanField(default=True)),
        migrations.AddField("platformsetting", "email_admin_alerts", models.BooleanField(default=True)),
    ]
