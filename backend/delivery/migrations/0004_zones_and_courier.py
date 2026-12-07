from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("delivery", "0003_partner_approval_fee"),
    ]

    operations = [
        migrations.AddField(model_name="deliverypartner", name="base_lat", field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True)),
        migrations.AddField(model_name="deliverypartner", name="base_lng", field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True)),
        migrations.AddField(model_name="deliverypartner", name="base_label", field=models.CharField(blank=True, max_length=120)),
        migrations.AddField(model_name="deliverypartner", name="radius_km", field=models.PositiveSmallIntegerField(default=25)),
        migrations.AddField(model_name="shipment", name="mode", field=models.CharField(choices=[("local", "Local rider"), ("courier", "Courier")], db_index=True, default="local", max_length=10)),
        migrations.AddField(model_name="shipment", name="distance_km", field=models.DecimalField(blank=True, decimal_places=1, max_digits=7, null=True)),
        migrations.AddField(model_name="shipment", name="pickup_source", field=models.CharField(blank=True, max_length=10)),
        migrations.AddField(model_name="shipment", name="dest_source", field=models.CharField(blank=True, max_length=10)),
        migrations.AddField(model_name="shipment", name="geo_tried_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="shipment", name="courier_name", field=models.CharField(blank=True, max_length=60)),
        migrations.AddField(model_name="shipment", name="tracking_number", field=models.CharField(blank=True, max_length=60)),
        migrations.AddField(model_name="shipment", name="tracking_url", field=models.URLField(blank=True, max_length=300)),
        migrations.AddField(model_name="shipment", name="expected_delivery", field=models.DateField(blank=True, null=True)),
        migrations.AddField(model_name="shipment", name="courier_shipped_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AlterField(
            model_name="shipment", name="status",
            field=models.CharField(choices=[("awaiting_partner", "Awaiting partner"), ("assigned", "Assigned"), ("out_for_delivery", "Out for delivery"), ("in_transit", "Shipped by courier"), ("delivered", "Delivered"), ("cancelled", "Cancelled")],
                                   db_index=True, default="awaiting_partner", max_length=20),
        ),
    ]
