from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0005_user_avatar_useractivity"),
    ]

    operations = [
        migrations.CreateModel(
            name="DeletedAccount",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(choices=[("customer", "Customer"), ("seller", "Seller"), ("admin", "Admin"), ("delivery", "Delivery partner")], db_index=True, max_length=10)),
                ("email_masked", models.CharField(max_length=120)),
                ("joined_at", models.DateTimeField(blank=True, null=True)),
                ("deleted_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("reason", models.CharField(blank=True, max_length=20)),
                ("feedback", models.CharField(blank=True, max_length=300)),
                ("orders_kept", models.PositiveIntegerField(default=0)),
                ("products_removed", models.PositiveIntegerField(default=0)),
            ],
            options={"ordering": ["-deleted_at", "-id"]},
        ),
    ]
