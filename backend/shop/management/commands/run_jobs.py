import time

from django.core.management.base import BaseCommand

from shop.jobs import run_all


class Command(BaseCommand):
    help = "Run SmartCart's background jobs once (abandoned orders, refund retries, courier claims, cleanup). Schedule every 5 minutes."

    def add_arguments(self, parser):
        parser.add_argument("--loop", type=int, default=0, metavar="SECONDS", help="keep running, waiting this many seconds between runs")

    def handle(self, *args, loop, **opts):
        while True:
            for name, result in run_all().items():
                self.stdout.write(f"{name}: {result}")
            if not loop:
                return
            time.sleep(loop)
