from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("delivery", "0002_serviceablepincode"),
    ]

    operations = [
        migrations.AddField(model_name="deliverypartner", name="approval", field=models.CharField(choices=[("pending", "Pending review"), ("approved", "Approved"), ("rejected", "Not approved")], db_index=True, default="approved", max_length=10)),
        migrations.AddField(model_name="deliverypartner", name="approval_note", field=models.CharField(blank=True, max_length=300)),
        migrations.AddField(model_name="deliverypartner", name="must_change_password", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="shipment", name="partner_fee", field=models.DecimalField(decimal_places=2, default=0, max_digits=8)),
    ]
