from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("adminpanel", "0002_platformsetting_return_window_days"),
    ]

    operations = [
        migrations.AddField(model_name="platformsetting", name="delivery_partner_fee", field=models.DecimalField(decimal_places=2, default=Decimal("40.00"), max_digits=8)),
    ]
