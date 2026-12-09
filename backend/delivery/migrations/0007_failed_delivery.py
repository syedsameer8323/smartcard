from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("delivery", "0006_central_delivery")]

    operations = [
        migrations.AddField("shipment", "delivery_attempts", models.PositiveSmallIntegerField(default=0)),
        migrations.AddField("shipment", "failure_reason", models.CharField(blank=True, max_length=30)),
        migrations.AddField("shipment", "failure_note", models.CharField(blank=True, max_length=200)),
        migrations.AddField("shipment", "failed_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("shipment", "return_started_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("shipment", "returned_at", models.DateTimeField(blank=True, null=True)),
        migrations.AlterField(
            "shipment", "status",
            models.CharField(choices=[("awaiting_partner", "Awaiting partner"), ("assigned", "Assigned"), ("out_for_delivery", "Out for delivery"),
                                      ("in_transit", "Shipped by courier"), ("delivered", "Delivered"), ("cancelled", "Cancelled"),
                                      ("failed_attempt", "Delivery attempt failed"), ("returning", "Returning to seller"), ("returned", "Returned to seller")],
                             db_index=True, default="awaiting_partner", max_length=20),
        ),
    ]
