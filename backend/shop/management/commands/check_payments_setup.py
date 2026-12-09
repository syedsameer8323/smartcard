"""One command that tells you whether payments, refunds and the background jobs are set up and working.

  python manage.py check_payments_setup

Prints OK / WARN / FAIL for each item. Exits with an error code if anything FAILs.
"""
import os
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from shop.models import JobRun, Order, Refund, WebhookEvent


class Command(BaseCommand):
    help = "Check that payments, the webhook, refunds and the scheduler are set up."

    def handle(self, *args, **opts):
        now = timezone.now()
        rows = []

        def add(level, text, hint=""):
            rows.append((level, text, hint))

        key = os.environ.get("RAZORPAY_KEY_ID", "")
        if not key:
            add("FAIL", "Razorpay keys", "Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in backend/.env")
        else:
            add("OK", f"Razorpay keys set ({'LIVE' if key.startswith('rzp_live_') else 'test'} mode)")
        add("OK" if os.environ.get("RAZORPAY_WEBHOOK_SECRET") else "FAIL", "Webhook secret",
            "" if os.environ.get("RAZORPAY_WEBHOOK_SECRET") else "Set RAZORPAY_WEBHOOK_SECRET (any long random text, same as in the Razorpay dashboard)")
        pending = [m for m, _ in MigrationExecutor(connection).migration_plan(MigrationExecutor(connection).loader.graph.leaf_nodes())]
        add("OK" if not pending else "FAIL", "Database migrations", "" if not pending else "Run: python manage.py migrate")
        last = WebhookEvent.objects.first()
        if last:
            add("OK", f"Webhook received (last: {last.event}, {int((now - last.received_at).total_seconds() // 60)} min ago)")
        else:
            add("WARN", "No webhook received yet", "Locally: python manage.py simulate_webhook --help. On a server: check the URL in the Razorpay dashboard")
        run = JobRun.objects.first()
        if run is None:
            add("FAIL", "Background jobs have never run", "Run: python manage.py run_jobs   (and schedule it every minute or so, see docs/SETUP_AND_TESTING.md)")
        elif now - run.started_at > timedelta(minutes=20):
            add("FAIL", f"Background jobs last ran {int((now - run.started_at).total_seconds() // 60)} min ago", "The scheduler has stopped")
        else:
            bad = JobRun.objects.filter(ok=False, started_at__gte=now - timedelta(hours=1)).count()
            add("OK" if not bad else "WARN", "Background jobs are running" + (f" ({bad} failed run(s) in the last hour)" if bad else ""))
        attention = Refund.objects.filter(status="needs_attention").count()
        waiting = Refund.objects.filter(status__in=("queued", "sending", "failed")).count()
        add("OK" if not attention else "FAIL", f"Refunds needing attention: {attention}", "" if not attention else "Admin -> Payments -> Payment health")
        add("OK" if not waiting else "WARN", f"Refunds waiting to be sent: {waiting}")
        stale = Order.objects.filter(payment_method__in=("razorpay", "upi_qr"), payment_status__in=("pending", "failed"), created_at__lt=now - timedelta(hours=1), items__status="pending").distinct().count()
        add("OK" if not stale else "WARN", f"Unpaid online orders older than 1 hour: {stale}", "" if not stale else "The expire job should have cancelled these: check it is running")
        failed = False
        for level, text, hint in rows:
            failed = failed or level == "FAIL"
            style = {"OK": self.style.SUCCESS, "WARN": self.style.WARNING, "FAIL": self.style.ERROR}[level]
            self.stdout.write(style(f"[{level:4}] ") + text + (f"\n         -> {hint}" if hint else ""))
        if failed:
            raise SystemExit(1)
