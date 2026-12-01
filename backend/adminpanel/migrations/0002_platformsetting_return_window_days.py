from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("adminpanel", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="platformsetting",
            name="return_window_days",
            field=models.PositiveSmallIntegerField(default=7),
        ),
    ]
