"""Pretend to be Razorpay, for local testing without a public URL.

Examples (run from the backend folder, with the same .env as the server):
  python manage.py simulate_webhook --order ORD-000012 --event payment.captured
  python manage.py simulate_webhook --order ORD-000012 --event payment.failed
  python manage.py simulate_webhook --refund-id rfnd_abc123 --event refund.processed
  python manage.py simulate_webhook --refund-id rfnd_abc123 --event refund.failed
Add --url http://127.0.0.1:8000/api/payments/razorpay/webhook/ to send it over HTTP to a running server instead.
"""
import hashlib
import hmac
import json
import os
import urllib.request
import uuid

from django.core.management.base import BaseCommand, CommandError

from shop.models import Order
from shop.payment_flow import process_webhook_request

EVENTS = ("payment.captured", "payment.failed", "order.paid", "refund.processed", "refund.failed")


class Command(BaseCommand):
    help = "Send a signed, fake Razorpay webhook (for local testing only)."

    def add_arguments(self, parser):
        parser.add_argument("--event", required=True, choices=EVENTS)
        parser.add_argument("--order", help="order code, e.g. ORD-000012 (for payment events)")
        parser.add_argument("--payment-id", default="", help="payment id to report (default: a made-up one)")
        parser.add_argument("--refund-id", default="", help="gateway refund id (for refund events)")
        parser.add_argument("--amount", type=int, default=0, help="amount in paise (default: the order total)")
        parser.add_argument("--url", default="", help="POST to this URL instead of processing directly")

    def handle(self, *args, **o):
        secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
        if not secret:
            raise CommandError("RAZORPAY_WEBHOOK_SECRET is not set. Put any random text in backend/.env, restart, and try again.")
        event = o["event"]
        if event.startswith("refund."):
            if not o["refund_id"]:
                raise CommandError("--refund-id is required for refund events (see the Refunds list in Admin -> Payments).")
            entity = {"refund": {"entity": {"id": o["refund_id"], "error_description": "Simulated failure"}}}
        else:
            if not o["order"]:
                raise CommandError("--order is required for payment events.")
            digits = "".join(ch for ch in o["order"] if ch.isdigit())
            order = Order.objects.filter(pk=int(digits)).first() if digits else None
            if order is None or not order.razorpay_order_id:
                raise CommandError(f"Order {o['order']} was not found, or it never started an online payment.")
            pay = {"id": o["payment_id"] or f"pay_sim{uuid.uuid4().hex[:12]}", "order_id": order.razorpay_order_id,
                   "amount": o["amount"] or int(order.total * 100), "currency": "INR", "status": "captured" if event != "payment.failed" else "failed"}
            entity = {"payment": {"entity": pay}, "order": {"entity": {"id": order.razorpay_order_id}}}
        raw = json.dumps({"event": event, "payload": entity}).encode()
        signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        event_id = f"evt_sim_{uuid.uuid4().hex[:16]}"
        if o["url"]:
            req = urllib.request.Request(o["url"], data=raw, headers={"Content-Type": "application/json", "X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": event_id})
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    code, body = resp.status, resp.read().decode()
            except urllib.error.HTTPError as exc:
                code, body = exc.code, exc.read().decode()
        else:
            code, body = process_webhook_request(raw, signature, event_id)
        self.stdout.write(f"{event} -> HTTP {code}: {body}")
