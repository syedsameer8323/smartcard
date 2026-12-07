import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("delivery", "0004_zones_and_courier"),
    ]

    operations = [
        migrations.AddField(model_name="deliverypartner", name="seller", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="own_riders", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="shipment", name="managed_by", field=models.CharField(choices=[("platform", "SmartCart rider"), ("seller", "Seller's own rider"), ("courier", "Courier")], default="platform", max_length=10)),
        migrations.AddField(model_name="shipment", name="delivery_claimed_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="shipment", name="delivery_proof_url", field=models.URLField(blank=True, max_length=500)),
        migrations.AddField(model_name="shipment", name="delivery_claim_note", field=models.CharField(blank=True, max_length=300)),
        migrations.AddField(model_name="shipment", name="customer_confirmed_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="shipment", name="delivery_disputed_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="shipment", name="dispute_reason", field=models.CharField(blank=True, max_length=300)),
        migrations.AddField(model_name="shipment", name="last_accuracy_m", field=models.FloatField(blank=True, null=True)),
        migrations.CreateModel(
            name="PartnerPayout",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("amount", models.DecimalField(decimal_places=2, max_digits=10)),
                ("reference", models.CharField(blank=True, max_length=120)),
                ("note", models.CharField(blank=True, max_length=300)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("partner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="payouts", to="delivery.deliverypartner")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
