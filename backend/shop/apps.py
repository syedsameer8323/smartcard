from django.apps import AppConfig


class ShopConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "shop"

    def ready(self):
        from . import checks, signals  # noqa: F401  (signals registers the seller notification mirror; checks the deploy warnings)
