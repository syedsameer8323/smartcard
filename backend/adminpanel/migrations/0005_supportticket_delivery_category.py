from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("adminpanel", "0004_platformsetting_local_delivery_km"),
    ]

    operations = [
        migrations.AlterField(
            model_name="supportticket", name="category",
            field=models.CharField(choices=[("order", "Order"), ("payment", "Payment"), ("refund", "Refund"), ("seller", "Seller"), ("delivery", "Delivery"), ("other", "Other")], default="other", max_length=10),
        ),
    ]
