from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("adminpanel", "0006_central_delivery_settings")]

    operations = [
        migrations.AddField("platformsetting", "online_refunds_need_approval", models.BooleanField(default=True)),
    ]
