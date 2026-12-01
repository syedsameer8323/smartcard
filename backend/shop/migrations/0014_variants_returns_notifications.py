from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0006_productvariant"),
        ("shop", "0013_review"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # --- variants on cart and order lines
        migrations.RemoveConstraint(model_name="cartitem", name="uniq_cart_user_product"),
        migrations.AddField(
            model_name="cartitem",
            name="variant",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="+", to="catalog.productvariant"),
        ),
        migrations.AddConstraint(
            model_name="cartitem",
            constraint=models.UniqueConstraint(condition=models.Q(("variant__isnull", True)), fields=("user", "product"), name="uniq_cart_user_product_novariant"),
        ),
        migrations.AddConstraint(
            model_name="cartitem",
            constraint=models.UniqueConstraint(fields=("user", "product", "variant"), name="uniq_cart_user_product_variant"),
        ),
        migrations.AddField(
            model_name="orderitem",
            name="variant",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="catalog.productvariant"),
        ),
        migrations.AddField(
            model_name="orderitem",
            name="variant_label",
            field=models.CharField(blank=True, max_length=60),
        ),
        # --- customer notifications
        migrations.CreateModel(
            name="CustomerNotification",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(default="info", max_length=20)),
                ("title", models.CharField(max_length=160)),
                ("message", models.CharField(blank=True, max_length=500)),
                ("link", models.CharField(blank=True, max_length=200)),
                ("is_read", models.BooleanField(db_index=True, default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="notifications", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at", "-id"]},
        ),
        migrations.AddIndex(
            model_name="customernotification",
            index=models.Index(fields=["user", "is_read", "-created_at"], name="custnotif_user_read_idx"),
        ),
        # --- back-in-stock alerts
        migrations.CreateModel(
            name="StockAlert",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("notified_at", models.DateTimeField(blank=True, null=True)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="stock_alerts", to="catalog.product")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="stock_alerts", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name="stockalert",
            constraint=models.UniqueConstraint(fields=("user", "product"), name="uniq_stock_alert_user_product"),
        ),
        # --- returns and replacements
        migrations.CreateModel(
            name="ReturnRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("refund", "Return for refund"), ("replacement", "Replacement")], default="refund", max_length=12)),
                ("reason", models.CharField(choices=[("damaged", "Arrived damaged"), ("defective", "Not working / defective"), ("wrong_item", "Wrong item received"), ("not_as_described", "Not as described"), ("no_longer_needed", "No longer needed"), ("other", "Other")], max_length=20)),
                ("note", models.CharField(blank=True, max_length=500)),
                ("status", models.CharField(choices=[("requested", "Requested"), ("approved", "Approved"), ("rejected", "Rejected"), ("received", "Item received"), ("completed", "Completed"), ("cancelled", "Cancelled")], db_index=True, default="requested", max_length=12)),
                ("seller_note", models.CharField(blank=True, max_length=500)),
                ("refund_amount", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ("refund_reference", models.CharField(blank=True, max_length=120)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("order_item", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="returns", to="shop.orderitem")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="return_requests", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="returnrequest",
            constraint=models.UniqueConstraint(condition=models.Q(("status__in", ["requested", "approved", "received"])), fields=("order_item",), name="one_open_return_per_item"),
        ),
    ]
