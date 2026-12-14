"""Refunds to online payments wait for an admin to approve them."""
from unittest import mock

from adminpanel.models import PlatformSetting
from shop.models import CustomerNotification, Refund
from shop.tests_cancellation import CancellationBase, REFUND
from users.models import Role, User


class ApprovalTests(CancellationBase):
    def setUp(self):
        super().setUp()
        PlatformSetting.objects.update_or_create(pk=1, defaults={"online_refunds_need_approval": True})
        self.admin = User.objects.create_user("adm@x.com", "Pass!word123", name="Admin", role=Role.ADMIN)

    def cancel_paid(self):
        order = self.place("razorpay")
        self.pay(order)
        self.client.force_authenticate(self.cust)
        with mock.patch(REFUND, return_value="rfnd_1") as sent, self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/orders/{order.id}/cancel/", {"reason": "changed_mind"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        return order, sent

    def test_a_cancelled_online_order_waits_for_approval_and_nothing_is_sent(self):
        order, sent = self.cancel_paid()
        sent.assert_not_called()
        refund = Refund.objects.get(order=order)
        self.assertEqual(refund.status, "awaiting_admin")
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Online refund to approve").exists())

    def test_the_admin_sees_which_items_the_refund_is_for(self):
        order, _ = self.cancel_paid()
        self.client.force_authenticate(self.admin)
        health = self.client.get("/api/admin/payments/health/").data
        row = health["online_to_approve"][0]
        self.assertEqual(sorted(i["name"] for i in row["items"]), ["A", "B"])
        self.assertEqual((row["order_code"], row["reason"]), (order.code, "I changed my mind"))
        self.assertTrue(any("waiting for your approval" in p for p in health["problems"]))

    def test_approving_sends_it_to_the_gateway_once_and_tells_the_customer(self):
        order, _ = self.cancel_paid()
        refund = Refund.objects.get(order=order)
        self.client.force_authenticate(self.admin)
        with mock.patch(REFUND, return_value="rfnd_9") as sent:
            r = self.client.post(f"/api/admin/payments/refunds/{refund.id}/approve/")
            self.assertEqual((r.status_code, r.data["status"], r.data["approved_by"]), (200, "processed", "Admin"), r.data)
            self.assertEqual(self.client.post(f"/api/admin/payments/refunds/{refund.id}/approve/").status_code, 422)   # not twice
        sent.assert_called_once()
        self.assertTrue(CustomerNotification.objects.filter(user=self.cust, title="Your refund was approved").exists())

    def test_the_background_job_never_sends_an_unapproved_refund(self):
        order, sent = self.cancel_paid()
        from shop.refund_flow import process_due_refunds
        with mock.patch(REFUND, return_value="rfnd_1") as sent:
            process_due_refunds()
        sent.assert_not_called()

    def test_an_admin_can_record_that_they_refunded_it_themselves(self):
        order, _ = self.cancel_paid()
        refund = Refund.objects.get(order=order)
        self.client.force_authenticate(self.admin)
        r = self.client.post(f"/api/admin/payments/refunds/{refund.id}/mark-done/", {"reference": "RZP-DASH-1"}, format="json")
        self.assertEqual((r.status_code, r.data["status"]), (200, "processed"))

    def test_only_full_admins_approve(self):
        order, _ = self.cancel_paid()
        refund = Refund.objects.get(order=order)
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.post(f"/api/admin/payments/refunds/{refund.id}/approve/").status_code, 403)

    def test_switching_approval_off_sends_refunds_automatically_again(self):
        PlatformSetting.objects.filter(pk=1).update(online_refunds_need_approval=False)
        order, sent = self.cancel_paid()
        sent.assert_called_once()
        self.assertEqual(Refund.objects.get(order=order).status, "processed")

    def test_a_late_payment_for_a_cancelled_order_is_always_refunded_at_once(self):
        from shop.refund_flow import queue_refund
        order = self.place("razorpay")
        with mock.patch(REFUND, return_value="rfnd_2"), self.captureOnCommitCallbacks(execute=True):
            refund = queue_refund(order, order.total, kind="late_payment", payment_id="pay_9")
        refund.refresh_from_db()
        self.assertEqual(refund.status, "processed")
