"""Failed deliveries (customer unavailable, wrong address, refused) and cash-on-delivery refunds."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from delivery import services
from delivery.models import Shipment, ShipmentStatus
from delivery.tests_central import FORM, CentralBase
from delivery.tests_zones import ZoneBase
from shop import returns
from shop.models import CustomerNotification, Order, OrderItem, Refund, ReturnRequest, SellerNotification
from shop.refund_flow import process_due_refunds, remind_cod_refunds
from shop.serializers import BusinessError

SEND = "shop.refund_flow.start_refund"


class OutForDelivery(CentralBase):
    def out(self, **kw):
        order, item, s = self.ready(**kw)
        services.assign_partner(s.pk, self.partner.pk)
        services.start_delivery(s.pk, self.partner_user)
        s.refresh_from_db()
        return order, item, s

    def fail(self, s, reason="customer_unavailable", note=""):
        self.login(self.partner_user)
        return self.client.post(f"/api/delivery/shipments/{s.id}/failed/", {"reason": reason, "note": note}, format="json")


class FailedAttemptTests(OutForDelivery):
    def test_the_rider_reports_a_failed_attempt_and_everyone_is_told(self):
        order, _, s = self.out()
        r = self.fail(s)
        self.assertEqual(r.status_code, 200, r.data)
        s.refresh_from_db()
        self.assertEqual((s.status, s.delivery_attempts, s.failure_reason), (ShipmentStatus.FAILED_ATTEMPT, 1, "customer_unavailable"))
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="We couldn't deliver your order").exists())
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Delivery failed").exists())
        self.assertEqual(r.data["failure"]["label"], "The customer was not available")
        # the rider still holds the parcel, so it stays on their list
        self.assertEqual([x["id"] for x in self.client.get("/api/delivery/shipments/").data["active"]], [s.id])

    def test_a_failure_needs_a_real_reason_and_a_parcel_that_is_out(self):
        _, _, s = self.out()
        self.assertEqual(self.fail(s, "because").status_code, 422)
        self.assertEqual(self.fail(s, "other", "no").status_code, 422)          # "other" needs a note
        self.assertEqual(self.fail(s, "other", "Gate was locked, security refused entry").status_code, 200)
        self.assertEqual(self.fail(s).status_code, 422)                          # already failed: not out for delivery any more
        self.login(self.seller)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/failed/", {"reason": "refused"}, format="json").status_code, 403)

    def test_an_admin_can_retry_with_a_fresh_delivery_code_and_the_rider_can_deliver(self):
        _, _, s = self.out()
        old_code = s.delivery_otp
        self.fail(s)
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/retry/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        s.refresh_from_db()
        self.assertEqual((s.status, s.delivery_attempts, s.otp_attempts), (ShipmentStatus.ASSIGNED, 1, 0))
        self.assertNotEqual(s.delivery_otp, old_code)
        services.start_delivery(s.pk, self.partner_user)
        s.refresh_from_db()
        with mock.patch("delivery.services.secrets.compare_digest", return_value=True):
            services.complete_delivery(s.pk, self.partner_user, s.delivery_otp)
        s.refresh_from_db()
        self.assertEqual((s.status, s.cod_amount), (ShipmentStatus.DELIVERED, Decimal("200.00")))

    def test_after_the_last_try_the_parcel_can_only_go_back(self):
        _, _, s = self.out()
        self.fail(s)
        services.retry_delivery(s.pk)
        services.start_delivery(s.pk, self.partner_user)
        self.fail(s, "refused")
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/retry/", {}, format="json").status_code, 422)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/return/", {}, format="json").status_code, 200)
        self.login(self.seller)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/return/", {}, format="json").status_code, 403)

    def test_retry_and_return_only_apply_to_failed_parcels(self):
        _, _, s = self.out()
        with self.assertRaises(BusinessError):
            services.retry_delivery(s.pk)
        with self.assertRaises(BusinessError):
            services.start_return(s.pk)


class ReturnToSellerTests(OutForDelivery):
    def setUp(self):
        super().setUp()
        from adminpanel.models import PlatformSetting
        PlatformSetting.objects.update_or_create(pk=1, defaults={"online_refunds_need_approval": False})  # these tests are about the gateway call

    def test_a_cod_parcel_goes_back_stock_returns_and_nothing_is_charged(self):
        order, item, s = self.out()
        stock_before = item.product.stock
        self.fail(s, "refused")
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/return/", {}, format="json")
        s.refresh_from_db()
        self.assertEqual(s.status, ShipmentStatus.RETURNING)
        self.assertTrue(SellerNotification.objects.filter(seller=self.seller, title="Parcel coming back").exists())
        self.login(self.seller)
        r = self.client.post(f"/api/seller/shipments/{s.id}/return-received/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        s.refresh_from_db(); item.refresh_from_db(); item.product.refresh_from_db()
        self.assertEqual((s.status, item.status, item.cancelled_by), (ShipmentStatus.RETURNED, "cancelled", "system"))
        self.assertEqual(item.product.stock, stock_before + item.quantity)
        self.assertEqual(s.partner_fee, Decimal("40.00"))                 # the rider still did the trip
        self.assertFalse(Refund.objects.filter(order=order).exists())     # cash on delivery: no money was taken
        self.assertEqual(self.client.post(f"/api/seller/shipments/{s.id}/return-received/", {}, format="json").status_code, 422)

    def test_a_prepaid_parcel_that_comes_back_is_refunded(self):
        order, _, s = self.out(method="razorpay", payment_status="paid")
        Order.objects.filter(pk=order.pk).update(payment_reference="pay_1")
        self.fail(s, "wrong_address")
        services.start_return(s.pk)
        with mock.patch(SEND, return_value="rfnd_back"), self.captureOnCommitCallbacks(execute=True):
            services.complete_return(s.pk)
        refund = Refund.objects.get(order=order)
        self.assertEqual((refund.kind, refund.amount, refund.status), ("cancellation", Decimal("200.00"), "processed"))

    def test_only_the_owning_seller_can_confirm_the_return(self):
        _, _, s = self.out()
        self.fail(s)
        services.start_return(s.pk)
        from users.models import Role, User
        other = User.objects.create_user("o@x.com", "Pass!word123", name="Other", role=Role.SELLER)
        self.login(other)
        self.assertEqual(self.client.post(f"/api/seller/shipments/{s.id}/return-received/", {}, format="json").status_code, 422)

    def test_the_scheduler_sends_forgotten_failed_parcels_back(self):
        _, _, a = self.out()
        self.fail(a)
        _, _, b = self.out()
        self.fail(b)
        _, _, c = self.out()
        self.fail(c)
        now = timezone.now()
        Shipment.objects.filter(pk=a.pk).update(delivery_attempts=2, failed_at=now - timedelta(hours=25))   # last try, 25 h: return
        Shipment.objects.filter(pk=b.pk).update(delivery_attempts=1, failed_at=now - timedelta(hours=25))   # still has a retry, 25 h: wait
        Shipment.objects.filter(pk=c.pk).update(delivery_attempts=1, failed_at=now - timedelta(hours=49))   # 49 h with no decision: return
        self.assertEqual(services.escalate_failed_deliveries()["returned_automatically"], 2)
        self.assertEqual([Shipment.objects.get(pk=x.pk).status for x in (a, b, c)], ["returning", "failed_attempt", "returning"])


class CourierReturnTests(ZoneBase):
    def test_a_courier_that_brings_the_parcel_back_is_handled_and_its_cost_counts(self):
        s = self.far_shipment()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", {**FORM, "courier_cost": "85"}, format="json")
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/return/", {"reason": "Courier could not find the address"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["status"], "returning")
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/return-received/", {}, format="json")
        self.assertEqual((r.status_code, r.data["status"]), (200, "returned"))
        eco = self.client.get("/api/admin/delivery/economics/").data
        self.assertEqual((eco["returned_parcels"], eco["returned_cost"], eco["delivery_costs"]), (1, 85.0, 85.0))


class CodRefundTests(OutForDelivery):
    def delivered_cod(self):
        order, item, s = self.out()
        with mock.patch("delivery.services.secrets.compare_digest", return_value=True):
            services.complete_delivery(s.pk, self.partner_user, s.delivery_otp)
        item.refresh_from_db()
        return order, item

    def refund_return(self, with_details=None):
        order, item = self.delivered_cod()
        rr = returns.create_request(self.customer, item.id, "refund", "defective", "Broken screen")
        if with_details:
            rr.payout_method, rr.payout_details = with_details
            rr.save()
        from delivery.models import ReturnPickup
        for action in ("approve", "received", "complete"):
            if action == "received":
                ReturnPickup.objects.filter(return_request=rr).update(status="delivered")   # the rider brought the item back
            returns.apply_action(rr.id, action, seller=self.seller)
        rr.refresh_from_db()
        return order, rr

    def test_a_cod_return_creates_a_refund_smartcart_pays_and_asks_for_the_account(self):
        order, rr = self.refund_return()
        refund = Refund.objects.get(order=order)
        self.assertEqual((refund.method, refund.status, refund.amount), ("manual", "awaiting_details", Decimal("200.00")))
        self.assertEqual(rr.refund_reference, "manual")
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="Where should we send your refund?").exists())
        with mock.patch(SEND) as send:
            process_due_refunds()
        send.assert_not_called()                                           # never goes through the gateway

    def test_the_customer_adds_upi_details_and_the_admin_pays_and_closes_it(self):
        order, rr = self.refund_return()
        self.login(self.customer)
        bad = self.client.post(f"/api/returns/{rr.id}/payout/", {"method": "upi", "upi_id": "nope"}, format="json")
        self.assertEqual(bad.status_code, 422)
        ok = self.client.post(f"/api/returns/{rr.id}/payout/", {"method": "upi", "upi_id": "ravi.k@okhdfc"}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual((ok.data["return"]["payout"], ok.data["return"]["needs_payout"]), ("ra***@okhdfc", False))   # masked for the customer's screen
        self.assertEqual(Refund.objects.get(order=order).status, "to_pay")
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="COD refund to pay").exists())
        self.login(self.admin)
        health = self.client.get("/api/admin/payments/health/").data
        self.assertEqual(health["cod_to_pay"][0]["payout"], "ravi.k@okhdfc")       # a full admin sees what they need to pay
        self.assertTrue(any("cash-on-delivery refund" in p for p in health["problems"]))
        refund = Refund.objects.get(order=order)
        self.assertEqual(self.client.post(f"/api/admin/payments/refunds/{refund.id}/retry/").status_code, 422)   # no gateway retry for these
        done = self.client.post(f"/api/admin/payments/refunds/{refund.id}/mark-done/", {"reference": "UTR998877"}, format="json")
        self.assertEqual((done.status_code, done.data["status"]), (200, "processed"))
        rr.refresh_from_db()
        self.assertEqual(rr.refund_reference, "manual:UTR998877")
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="Your refund has been sent").exists())

    def test_details_given_up_front_make_the_refund_ready_to_pay_at_once(self):
        order, _ = self.refund_return(with_details=("upi", "ravi@okhdfc"))
        self.assertEqual(Refund.objects.get(order=order).status, "to_pay")

    def test_bank_details_are_validated_and_masked(self):
        _, rr = self.refund_return()
        self.login(self.customer)
        good = {"method": "bank", "account_name": "Ravi Kumar", "account_number": "123456789012", "ifsc": "hdfc0001234"}
        for bad in ({"account_number": "12"}, {"ifsc": "XYZ"}, {"account_name": ""}):
            self.assertEqual(self.client.post(f"/api/returns/{rr.id}/payout/", {**good, **bad}, format="json").status_code, 422, bad)
        ok = self.client.post(f"/api/returns/{rr.id}/payout/", good, format="json")
        self.assertEqual(ok.data["return"]["payout"], "A/C ****9012")
        self.login(self.support)   # support staff can see the list but not the account
        row = self.client.get("/api/admin/payments/refunds/?status=to_pay").data["results"][0]
        self.assertEqual(row["payout"], "A/C ****9012")

    def test_nothing_can_be_marked_paid_before_the_customer_gives_details_and_others_cannot_use_the_endpoint(self):
        order, rr = self.refund_return()
        refund = Refund.objects.get(order=order)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/payments/refunds/{refund.id}/mark-done/", {"reference": "UTR1234"}, format="json").status_code, 422)
        from users.models import Role, User
        stranger = User.objects.create_user("c2@x.com", "Pass!word123", name="C2", role=Role.CUSTOMER)
        self.login(stranger)
        self.assertEqual(self.client.post(f"/api/returns/{rr.id}/payout/", {"method": "upi", "upi_id": "a.b@okhdfc"}, format="json").status_code, 404)

    def test_online_paid_returns_do_not_need_payout_details(self):
        order, item, s = self.out(method="razorpay", payment_status="paid")
        Order.objects.filter(pk=order.pk).update(payment_reference="pay_9")
        with mock.patch("delivery.services.secrets.compare_digest", return_value=True):
            services.complete_delivery(s.pk, self.partner_user, s.delivery_otp)
        item.refresh_from_db()
        rr = returns.create_request(self.customer, item.id, "refund", "defective", "Broken")
        self.login(self.customer)
        self.assertEqual(self.client.post(f"/api/returns/{rr.id}/payout/", {"method": "upi", "upi_id": "a.b@okhdfc"}, format="json").status_code, 422)

    def test_the_scheduler_reminds_the_customer_once(self):
        order, _ = self.refund_return()
        Refund.objects.filter(order=order).update(created_at=timezone.now() - timedelta(days=3))
        self.assertEqual(remind_cod_refunds(), 1)
        self.assertEqual(remind_cod_refunds(), 0)
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="We still need your refund details").exists())
