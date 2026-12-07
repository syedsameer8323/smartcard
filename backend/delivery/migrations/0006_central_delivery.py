from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("delivery", "0005_payments_and_courier_proof")]

    operations = [
        migrations.AddField("shipment", "ready_for_pickup_at", models.DateTimeField(blank=True, db_index=True, null=True)),
        migrations.AddField("shipment", "courier_cost", models.DecimalField(decimal_places=2, default=0, max_digits=9)),
        migrations.AddField("shipment", "courier_paid_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("shipment", "courier_payment_ref", models.CharField(blank=True, max_length=120)),
        migrations.AddField("shipment", "cod_amount", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
        migrations.AddField("shipment", "cod_remitted_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("shipment", "cod_remit_ref", models.CharField(blank=True, max_length=120)),
        migrations.AddField("shipment", "seller_fee", models.DecimalField(decimal_places=2, default=0, max_digits=8)),
        # Parcels that already exist were ready the moment they were created.
        migrations.RunSQL(
            "UPDATE delivery_shipment SET ready_for_pickup_at = created_at WHERE ready_for_pickup_at IS NULL",
            migrations.RunSQL.noop,
        ),
    ]
