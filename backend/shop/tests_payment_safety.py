"""Money and stock safety: abandoned orders, late payments, repeat-safe refunds, webhooks, the scheduler, saved commission."""
import hashlib
import hmac
import json
import os
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.utils import timezone

from users.models import AuditLog
from shop import jobs
from shop.models import Coupon, CustomerNotification, JobRun, Order, OrderItem, Refund, WebhookEvent
from shop.refund_flow import MAX_ATTEMPTS, gateway_refund_event, mark_done_manually, process_due_refunds, process_refund, retry_now
from shop.refunds import RefundError, start_refund
from shop.tests_cancellation import CancellationBase
from users.models import Role, SellerProfile, User

KEYS = {"RAZORPAY_KEY_ID": "rzp_test_abc", "RAZORPAY_KEY_SECRET": "secret", "RAZORPAY_WEBHOOK_SECRET": "whsec"}
SEND = "shop.refund_flow.start_refund"


class Base(CancellationBase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user("adm@x.com", "Pass!word123", name="Admin", role=Role.ADMIN)
        patcher = mock.patch.dict(os.environ, KEYS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def old(self, order, minutes=60, **fields):
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=minutes), **fields)
        return Order.objects.get(pk=order.pk)

    def stock(self):
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        return self.a.stock, self.b.stock


class AbandonedOrderTests(Base):
    GATEWAY = mock.patch("shop.jobs.gateway_client", return_value=object())

    def test_an_unpaid_online_order_is_cancelled_and_its_stock_and_coupon_come_back(self):
        Coupon.objects.create(code="TENOFF", discount_type="percentage", discount_value=10, seller=self.seller, usage_limit=5)
        order = self.old(self.place("razorpay", coupon="TENOFF"), razorpay_order_id="order_x")
        self.assertEqual(self.stock(), (9, 9))
        self.assertEqual(Coupon.objects.get(code="TENOFF").reserved_count, 1)
        with self.GATEWAY, mock.patch("shop.jobs.captured_payment_for", return_value=None):
            result = jobs.expire_abandoned_orders()
        self.assertEqual(result["cancelled"], 1)
        self.assertEqual(self.stock(), (10, 10))
        self.assertEqual(Coupon.objects.get(code="TENOFF").reserved_count, 0)
        items = OrderItem.objects.filter(order=order)
        self.assertEqual(set(items.values_list("status", flat=True)), {"cancelled"})
        self.assertEqual(items.first().cancelled_by, "system")
        self.assertTrue(CustomerNotification.objects.filter(user=self.cust, title="Order cancelled").exists())
        self.assertFalse(Refund.objects.exists())          # nothing was paid, so nothing to refund

    def test_a_recent_order_is_left_alone(self):
        order = self.old(self.place("razorpay"), minutes=2, razorpay_order_id="order_x")
        with self.GATEWAY, mock.patch("shop.jobs.captured_payment_for", return_value=None):
            self.assertEqual(jobs.expire_abandoned_orders()["checked"], 0)
        self.assertEqual(OrderItem.objects.filter(order=order, status="cancelled").count(), 0)

    def test_an_order_that_was_actually_paid_is_confirmed_not_cancelled(self):
        order = self.old(self.place("razorpay"), razorpay_order_id="order_x")
        with self.GATEWAY, mock.patch("shop.jobs.captured_payment_for", return_value="pay_9"):
            result = jobs.expire_abandoned_orders()
        order.refresh_from_db()
        self.assertEqual((result["found_paid"], order.payment_status, order.payment_reference), (1, "paid", "pay_9"))
        self.assertEqual(OrderItem.objects.filter(order=order, status="cancelled").count(), 0)

    def test_when_the_gateway_cannot_be_asked_the_order_is_never_cancelled_blind(self):
        order = self.old(self.place("razorpay"), razorpay_order_id="order_x")
        with self.GATEWAY, mock.patch("shop.jobs.captured_payment_for", side_effect=RuntimeError("timeout")):
            self.assertEqual(jobs.expire_abandoned_orders()["skipped"], 1)
        with mock.patch.dict(os.environ, {"RAZORPAY_KEY_ID": "", "RAZORPAY_KEY_SECRET": ""}):
            self.assertEqual(jobs.expire_abandoned_orders()["skipped"], 1)
        self.assertEqual(OrderItem.objects.filter(order=order, status="cancelled").count(), 0)

    def test_a_card_or_upi_checkout_expires_after_five_minutes_but_a_qr_order_gets_longer(self):
        card = self.old(self.place("razorpay"), minutes=6, razorpay_order_id="order_c")
        qr = self.old(self.place("upi_qr"), minutes=10)
        with self.GATEWAY, mock.patch("shop.jobs.captured_payment_for", return_value=None):
            jobs.expire_abandoned_orders()
        self.assertEqual(OrderItem.objects.filter(order=card, status="cancelled").count(), 2)
        self.assertEqual(OrderItem.objects.filter(order=qr, status="cancelled").count(), 0)      # QR links live at least 15 minutes
        Order.objects.filter(pk=qr.pk).update(created_at=timezone.now() - timedelta(minutes=21))
        jobs.expire_abandoned_orders()
        self.assertEqual(OrderItem.objects.filter(order=qr, status="cancelled").count(), 2)

    def test_an_order_that_never_reached_the_gateway_needs_no_gateway_check(self):
        order = self.old(self.place("upi_qr"))
        self.assertEqual(jobs.expire_abandoned_orders()["cancelled"], 1)
        self.assertEqual(self.stock(), (10, 10))
        self.assertEqual(OrderItem.objects.filter(order=order, status="cancelled").count(), 2)

    def test_cod_and_seller_handled_orders_are_never_touched(self):
        cod = self.old(self.place("cod"))
        handled = self.old(self.place("razorpay"), razorpay_order_id="order_y")
        OrderItem.objects.filter(order=handled, product=self.a).update(status="confirmed")
        with self.GATEWAY, mock.patch("shop.jobs.captured_payment_for", return_value=None):
            jobs.expire_abandoned_orders()
        self.assertEqual(OrderItem.objects.filter(order=cod, status="cancelled").count(), 0)
        self.assertEqual(OrderItem.objects.filter(order=handled, status="cancelled").count(), 0)


class LatePaymentTests(Base):
    def webhook(self, event="payment.captured", **ent):
        body = json.dumps({"event": event, "payload": {"payment": {"entity": {"id": "pay_late", "order_id": "order_x", "amount": 40000,
                                                                            "currency": "INR", "status": "captured", **ent}}}}).encode()
        sig = hmac.new(b"whsec", body, hashlib.sha256).hexdigest()
        return self.client.post("/api/payments/razorpay/webhook/", data=body, content_type="application/json",
                                HTTP_X_RAZORPAY_SIGNATURE=sig, HTTP_X_RAZORPAY_EVENT_ID=f"evt_{event}_{ent.get('id', '1')}")

    def test_money_for_a_cancelled_order_is_refunded_automatically(self):
        order = self.old(self.place("razorpay"), minutes=45, razorpay_order_id="order_x")
        self.assertEqual(self.cancel(order).status_code, 200)       # unpaid, so nothing to refund yet
        self.client.force_authenticate(None)
        with mock.patch(SEND, return_value="rfnd_auto") as send, self.captureOnCommitCallbacks(execute=True):
            r = self.webhook()
        self.assertEqual((r.status_code, r.data["status"]), (200, "refunded_late"))
        refund = Refund.objects.get(order=order)
        self.assertEqual((refund.kind, refund.amount, refund.status, refund.gateway_refund_id), ("late_payment", Decimal("400.00"), "processed", "rfnd_auto"))
        self.assertEqual(send.call_args.kwargs["payment_id"], "pay_late")
        self.assertTrue(AuditLog.objects.filter(action="payment.captured_on_cancelled").exists())
        self.assertTrue(CustomerNotification.objects.filter(user=self.cust, title="Payment will be refunded").exists())

    def test_the_browser_verify_path_refunds_too_instead_of_leaving_the_money(self):
        order = self.old(self.place("razorpay"), minutes=45, razorpay_order_id="order_x")
        self.assertEqual(self.cancel(order).status_code, 200)
        sig = hmac.new(b"secret", b"order_x|pay_v", hashlib.sha256).hexdigest()
        fake = mock.Mock()
        fake.payment.fetch.return_value = {"order_id": "order_x", "status": "captured", "amount": 40000, "currency": "INR"}
        self.client.force_authenticate(self.cust)
        with mock.patch("razorpay.Client", return_value=fake), mock.patch(SEND, return_value="rfnd_v"), self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/payments/razorpay/{order.id}/verify/",
                                 {"razorpay_payment_id": "pay_v", "razorpay_order_id": "order_x", "razorpay_signature": sig}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("refunded", r.data["message"])
        self.assertEqual(Refund.objects.get(order=order).status, "processed")

    def test_a_wrong_amount_is_not_confirmed_and_admins_are_told(self):
        order = self.place("razorpay")
        Order.objects.filter(pk=order.pk).update(razorpay_order_id="order_x")
        r = self.webhook(amount=100)
        self.assertEqual(r.data["status"], "mismatch")
        self.assertEqual(Order.objects.get(pk=order.pk).payment_status, "pending")
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Payment amount mismatch").exists())


class WebhookTests(Base):
    def send(self, body, event_id="evt_1", secret="whsec"):
        raw = json.dumps(body).encode()
        sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return self.client.post("/api/payments/razorpay/webhook/", data=raw, content_type="application/json",
                                HTTP_X_RAZORPAY_SIGNATURE=sig, HTTP_X_RAZORPAY_EVENT_ID=event_id)

    def captured(self, order_id="order_x"):
        return {"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_1", "order_id": order_id, "amount": 40000, "currency": "INR", "status": "captured"}}}}

    def test_a_repeated_delivery_is_applied_once_and_every_event_is_recorded(self):
        order = self.place("razorpay")
        Order.objects.filter(pk=order.pk).update(razorpay_order_id="order_x")
        self.assertEqual(self.send(self.captured()).data["status"], "paid")
        self.assertEqual(self.send(self.captured()).data["status"], "duplicate")
        self.assertEqual(WebhookEvent.objects.count(), 1)
        self.assertEqual(WebhookEvent.objects.get().outcome, "paid")
        self.assertEqual(Order.objects.get(pk=order.pk).payment_status, "paid")

    def test_a_failure_while_processing_answers_500_so_razorpay_retries(self):
        order = self.place("razorpay")
        Order.objects.filter(pk=order.pk).update(razorpay_order_id="order_x")
        with mock.patch("shop.payment_flow.settle_payment", side_effect=RuntimeError("db down")):
            self.assertEqual(self.send(self.captured()).status_code, 500)
        self.assertTrue(WebhookEvent.objects.get().error)
        self.assertEqual(self.send(self.captured()).data["status"], "paid")      # the retry is processed, not mistaken for a duplicate

    def test_refund_events_update_the_refund_and_a_failure_raises_an_alert(self):
        order = self.place("razorpay")
        self.pay(order)
        with mock.patch(SEND, return_value="rfnd_77"), self.captureOnCommitCallbacks(execute=True):
            self.cancel(order)
        self.assertEqual(self.send({"event": "refund.processed", "payload": {"refund": {"entity": {"id": "rfnd_77"}}}}, "e1").data["status"], "refund-processed")
        r = self.send({"event": "refund.failed", "payload": {"refund": {"entity": {"id": "rfnd_77", "error_description": "Bank rejected"}}}}, "e2")
        self.assertEqual(r.data["status"], "refund-failed")
        refund = Refund.objects.get(order=order)
        self.assertEqual((refund.status, refund.last_error), ("needs_attention", "Bank rejected"))
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Refund needs attention").exists())

    def test_a_failed_attempt_after_payment_never_unpays_the_order(self):
        order = self.place("razorpay")
        Order.objects.filter(pk=order.pk).update(razorpay_order_id="order_x")
        self.send(self.captured(), "e1")
        failed = {"event": "payment.failed", "payload": {"payment": {"entity": {"id": "pay_0", "order_id": "order_x"}}}}
        self.send(failed, "e2")
        self.assertEqual(Order.objects.get(pk=order.pk).payment_status, "paid")


class RefundEngineTests(Base):
    def paid_cancelled(self):
        order = self.place("razorpay")
        self.pay(order)
        with mock.patch(SEND, side_effect=RefundError("down")), self.captureOnCommitCallbacks(execute=True):
            self.cancel(order)
        return order, Refund.objects.get(order=order)

    def due(self, refund):
        Refund.objects.filter(pk=refund.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))

    def test_a_refund_is_sent_exactly_once_however_many_times_the_job_runs(self):
        _, refund = self.paid_cancelled()
        self.due(refund)
        with mock.patch(SEND, return_value="rfnd_1") as send:
            for _ in range(3):
                process_refund(refund.pk)
                process_due_refunds()
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.kwargs["ref"], f"smartcart-refund-{refund.pk}")

    def test_after_the_maximum_attempts_an_admin_is_asked_to_step_in(self):
        _, refund = self.paid_cancelled()
        with mock.patch(SEND, side_effect=RefundError("still down")):
            for _ in range(MAX_ATTEMPTS):
                self.due(refund)
                process_refund(refund.pk)
        refund.refresh_from_db()
        self.assertEqual((refund.status, refund.attempts), ("needs_attention", MAX_ATTEMPTS))
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Refund needs attention").exists())
        with mock.patch(SEND, return_value="rfnd_ok"):
            self.assertEqual(retry_now(refund.pk).status, "processed")        # an admin's retry button

    def test_a_refund_left_half_sent_by_a_crash_is_picked_up_and_checked_not_repeated(self):
        _, refund = self.paid_cancelled()
        Refund.objects.filter(pk=refund.pk).update(status="sending", updated_at=timezone.now() - timedelta(hours=1))
        with mock.patch(SEND, return_value="rfnd_after_crash") as send:
            process_due_refunds()
        self.assertEqual(send.call_count, 1)
        self.assertEqual(Refund.objects.get(pk=refund.pk).status, "processed")

    def test_a_request_whose_answer_was_lost_is_found_at_razorpay_and_not_refunded_twice(self):
        _, refund = self.paid_cancelled()
        fake = mock.Mock()
        fake.payment.fetch_multiple_refund.return_value = {"items": [{"id": "rfnd_already", "notes": {"refund_ref": refund.reference}}]}
        with mock.patch.dict(os.environ, {"RAZORPAY_KEY_ID": "rzp_live_x"}), mock.patch("razorpay.Client", return_value=fake):
            found = start_refund(refund.order, refund.amount, payment_id="pay_123", ref=refund.reference)
        self.assertEqual(found, "rfnd_already")
        fake.payment.refund.assert_not_called()

    def test_money_returned_by_hand_stops_the_retries(self):
        _, refund = self.paid_cancelled()
        mark_done_manually(refund.pk, "UTR12345")
        refund.refresh_from_db()
        self.assertEqual((refund.status, refund.gateway_refund_id), ("processed", "manual:UTR12345"))
        with mock.patch(SEND) as send:
            process_due_refunds()
        send.assert_not_called()

    def test_admin_screens_list_retry_and_close_refunds_but_only_for_full_admins(self):
        _, refund = self.paid_cancelled()
        self.client.force_authenticate(self.admin)
        health = self.client.get("/api/admin/payments/health/").data
        self.assertEqual(health["mode"], "test")
        self.assertTrue(health["webhook_secret_set"])
        self.assertEqual(health["refunds"]["failed"], 1)
        self.assertEqual(health["attention"][0]["id"], refund.id)
        self.assertTrue(any("Background jobs" in p for p in health["problems"]))
        with mock.patch(SEND, return_value="rfnd_admin"):
            self.assertEqual(self.client.post(f"/api/admin/payments/refunds/{refund.id}/retry/").data["status"], "processed")
        self.assertEqual(self.client.post(f"/api/admin/payments/refunds/{refund.id}/mark-done/", {"reference": "x"}, format="json").status_code, 422)
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.get("/api/admin/payments/health/").status_code, 403)


class SchedulerTests(Base):
    def test_run_all_runs_every_job_logs_it_and_survives_a_failing_job(self):
        with mock.patch("shop.jobs.expire_abandoned_orders", side_effect=RuntimeError("boom")):
            with mock.patch.object(jobs, "JOBS", (("expire_abandoned_orders", jobs.expire_abandoned_orders),) + jobs.JOBS[1:]):
                results = jobs.run_all()
        self.assertEqual(set(results), {"expire_abandoned_orders", "send_refunds", "failed_deliveries", "courier_claims", "cleanup"})
        self.assertFalse(JobRun.objects.get(name="expire_abandoned_orders").ok)
        self.assertTrue(JobRun.objects.get(name="send_refunds").ok)

    def test_the_run_jobs_command_works(self):
        call_command("run_jobs", verbosity=0)
        self.assertEqual(JobRun.objects.count(), 5)

    def test_the_http_trigger_needs_the_secret_token(self):
        self.assertEqual(self.client.post("/api/internal/run-jobs/").status_code, 503)
        with mock.patch.dict(os.environ, {"JOBS_TOKEN": "tok"}):
            self.assertEqual(self.client.post("/api/internal/run-jobs/").status_code, 403)
            self.assertEqual(self.client.post("/api/internal/run-jobs/", HTTP_X_JOBS_TOKEN="nope").status_code, 403)
            ok = self.client.post("/api/internal/run-jobs/", HTTP_X_JOBS_TOKEN="tok")
        self.assertEqual(ok.status_code, 200)
        self.assertIn("send_refunds", ok.data)


class SavedCommissionTests(Base):
    def setUp(self):
        super().setUp()
        SellerProfile.objects.create(user=self.seller, store_name="Shop", status="approved", commission_rate=Decimal("10.00"))

    def deliver(self, order):
        OrderItem.objects.filter(order=order).update(status="delivered", delivered_at=timezone.now())

    def test_changing_the_rate_later_does_not_rewrite_past_earnings(self):
        from adminpanel.finance_views import ledger_queryset, ledger_row
        profile = SellerProfile.objects.get(user=self.seller)
        SellerProfile.objects.filter(pk=profile.pk).update(commission_rate=Decimal("10.00"))
        first = self.place("cod")
        self.assertEqual(set(OrderItem.objects.filter(order=first).values_list("commission_rate", flat=True)), {Decimal("10.00")})
        self.deliver(first)
        SellerProfile.objects.filter(pk=profile.pk).update(commission_rate=Decimal("25.00"))
        row = ledger_row(ledger_queryset().get(user=self.seller))
        self.assertEqual((row["gross"], row["commission"]), ("400.00", "40.00"))     # still 10%, not 25%
        second = self.place("cod")
        self.assertEqual(set(OrderItem.objects.filter(order=second).values_list("commission_rate", flat=True)), {Decimal("25.00")})
        self.deliver(second)
        row = ledger_row(ledger_queryset().get(user=self.seller))
        self.assertEqual((row["gross"], row["commission"]), ("800.00", "140.00"))    # 40 at 10% + 100 at 25%

    def test_seller_earnings_pages_use_the_saved_rate_too(self):
        SellerProfile.objects.filter(user=self.seller).update(commission_rate=Decimal("10.00"))
        order = self.place("cod")
        self.deliver(order)
        SellerProfile.objects.filter(user=self.seller).update(commission_rate=Decimal("50.00"))
        self.client.force_authenticate(self.seller)
        data = self.client.get("/api/seller/earnings/").data
        self.assertEqual((data["account"]["commission"], data["period"]["commission"]), ("40.00", "40.00"))


class UnpaidOrderGateTests(Base):
    def seller_move(self, item, status):
        self.client.force_authenticate(self.seller)
        return self.client.patch(f"/api/seller/orders/{item.id}/", {"status": status}, format="json")

    def test_a_seller_cannot_start_on_an_online_order_that_is_not_paid(self):
        order = self.place("razorpay")
        item = OrderItem.objects.filter(order=order).first()
        r = self.seller_move(item, "confirmed")
        self.assertEqual(r.status_code, 422)
        self.assertIn("waiting for the customer's payment", r.data["message"])
        Order.objects.filter(pk=order.pk).update(payment_status="paid")
        self.assertEqual(self.seller_move(item, "confirmed").status_code, 200)

    def test_a_seller_may_still_cancel_an_unpaid_online_order_and_cod_is_unaffected(self):
        item = OrderItem.objects.filter(order=self.place("razorpay")).first()
        self.assertEqual(self.seller_move(item, "cancelled").status_code, 200)
        cod_item = OrderItem.objects.filter(order=self.place("cod")).first()
        self.assertEqual(self.seller_move(cod_item, "confirmed").status_code, 200)

    def test_sellers_hear_about_online_orders_only_once_paid_and_about_cod_at_once(self):
        from shop.models import SellerNotification
        online = self.place("razorpay")
        self.assertFalse(SellerNotification.objects.filter(order=online, title="New order received").exists())
        cod = self.place("cod")
        self.assertTrue(SellerNotification.objects.filter(order=cod, title="New order received").exists())


class HealthTotalsTests(Base):
    def test_health_shows_what_was_sent_what_is_waiting_and_marks_test_mode_refunds(self):
        order = self.place("razorpay")
        self.pay(order)
        with mock.patch(SEND, return_value="test_refund_sim_1"), self.captureOnCommitCallbacks(execute=True):
            self.cancel(order)
        sent = self.place("razorpay")
        self.pay(sent)
        with mock.patch(SEND, side_effect=RefundError("down")), self.captureOnCommitCallbacks(execute=True):
            self.cancel(sent)
        self.client.force_authenticate(self.admin)
        h = self.client.get("/api/admin/payments/health/").data
        t = h["refund_totals"]
        self.assertEqual((t["sent_count"], t["sent_amount"], t["simulated_count"]), (1, 400.0, 1))
        self.assertEqual((t["waiting_count"], t["waiting_amount"]), (1, 400.0))
        self.assertEqual(len(h["recent_refunds"]), 2)
        self.assertTrue(any(r["simulated"] for r in h["recent_refunds"]))


class SellerReturningParcelsTests(Base):
    def test_returned_parcels_are_listed_for_the_seller_even_though_their_order_was_cancelled(self):
        from delivery.models import Shipment
        order = self.place("cod")
        s = Shipment.objects.create(order=order, seller=self.seller, status="returning", delivery_otp="123456",
                                    pickup_address="Shop", dest_address="Home", failure_reason="refused")
        s.items.set(OrderItem.objects.filter(order=order))
        self.client.force_authenticate(self.seller)
        self.assertEqual([x["id"] for x in self.client.get("/api/seller/shipments/?scope=returns").data["results"]], [s.id])
        OrderItem.objects.filter(order=order).update(status="cancelled")
        Shipment.objects.filter(pk=s.pk).update(status="returned")
        self.assertEqual([x["id"] for x in self.client.get("/api/seller/shipments/?scope=returns").data["results"]], [s.id])
        self.assertEqual(self.client.get("/api/seller/shipments/").data["results"], [])    # the normal list still skips it


class CommandTests(Base):
    def test_simulate_webhook_pays_an_order_without_razorpay(self):
        from io import StringIO
        order = self.place("razorpay")
        Order.objects.filter(pk=order.pk).update(razorpay_order_id="order_sim")
        out = StringIO()
        call_command("simulate_webhook", "--event", "payment.captured", "--order", order.code, stdout=out)
        self.assertIn("HTTP 200", out.getvalue())
        self.assertEqual(Order.objects.get(pk=order.pk).payment_status, "paid")

    def test_check_payments_setup_reports_problems_then_passes_once_things_are_running(self):
        from io import StringIO
        out = StringIO()
        with self.assertRaises(SystemExit):
            call_command("check_payments_setup", stdout=out)          # jobs never ran yet
        self.assertIn("Background jobs have never run", out.getvalue())
        call_command("run_jobs", verbosity=0)
        simulate = self.place("razorpay")
        Order.objects.filter(pk=simulate.pk).update(razorpay_order_id="order_s2")
        call_command("simulate_webhook", "--event", "payment.captured", "--order", simulate.code, stdout=StringIO())
        out = StringIO()
        call_command("check_payments_setup", stdout=out)
        self.assertNotIn("[FAIL]", out.getvalue())
