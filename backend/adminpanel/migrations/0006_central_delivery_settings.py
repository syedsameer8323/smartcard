from decimal import Decimal

from django.db import migrations, models


def make_shipping_free(apps, schema_editor):
    apps.get_model("adminpanel", "PlatformSetting").objects.update(shipping_fee=Decimal("0.00"), free_shipping_above=Decimal("0.00"))


class Migration(migrations.Migration):
    dependencies = [("adminpanel", "0005_supportticket_delivery_category")]

    operations = [
        migrations.AddField("platformsetting", "auto_assign_partners", models.BooleanField(default=False)),
        migrations.AddField("platformsetting", "seller_logistics_fee", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=8)),
        migrations.RunPython(make_shipping_free, migrations.RunPython.noop),
    ]
