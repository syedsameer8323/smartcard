from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0003_festival_offer"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="admin_hidden",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="product",
            name="admin_hidden_reason",
            field=models.CharField(blank=True, max_length=300),
        ),
    ]
