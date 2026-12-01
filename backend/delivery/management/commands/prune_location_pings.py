from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from delivery.models import LocationPing


class Command(BaseCommand):
    help = "Delete GPS pings older than N days (default 7). Run daily from a cron job."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7)

    def handle(self, *args, days, **opts):
        deleted, _ = LocationPing.objects.filter(created_at__lt=timezone.now() - timedelta(days=days)).delete()
        self.stdout.write(f"Deleted {deleted} old location pings.")
