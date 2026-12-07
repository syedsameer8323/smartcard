from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("adminpanel", "0003_platformsetting_delivery_partner_fee"),
    ]

    operations = [
        migrations.AddField(model_name="platformsetting", name="local_delivery_km", field=models.PositiveSmallIntegerField(default=40)),
    ]
