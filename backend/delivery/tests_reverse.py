"""Reverse logistics: collecting an approved return from the customer and bringing it to the seller."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from delivery import reverse
from delivery.models import PickupStatus, ReturnPickup
from delivery.tests import Base
from shop.models import CustomerNotification, OrderItem, ReturnRequest, SellerNotification

MUMBAI = (19.0760, 72.8777)


class ReverseBase(Base):
    def returned(self, kind="refund", **kw):
        """A delivered item the customer has asked to return, approved by the seller (which creates the pickup)."""
        order, item = self.make_order(status="delivered", **kw)
        OrderItem.objects.filter(pk=item.pk).update(delivered_at=timezone.now() - timedelta(days=1))
        self.login(self.customer)
        r = self.client.post(f"/api/orders/items/{item.id}/return/", {"kind": kind, "reason": "damaged"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        rid = r.data["return"]["id"]
        self.login(self.seller)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(f"/api/seller/returns/{rid}/approve/").status_code, 200)
        return order, item, ReturnRequest.objects.get(pk=rid), ReturnPickup.objects.get(return_request_id=rid)


class CreationTests(ReverseBase):
    def test_approving_a_return_creates_a_pickup_with_both_addresses_and_a_code(self):
        _, _, rr, p = self.returned()
        self.assertEqual(p.status, PickupStatus.AWAITING_PARTNER)
        self.assertEqual(len(p.pickup_code), 6)
        self.assertEqual((p.seller_address, p.customer_name), ("Shop, Madhapur", "Cust"))
        self.assertIsNotNone(p.distance_km)
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Return pickup to arrange").exists())

    def test_replacements_are_collected_too_and_a_second_approval_does_not_double_up(self):
        _, _, rr, p = self.returned(kind="replacement")
        self.assertEqual(reverse.create_pickup(rr).pk, p.pk)
        self.assertEqual(ReturnPickup.objects.count(), 1)

    def test_a_declined_return_has_no_pickup(self):
        order, item = self.make_order(status="delivered")
        OrderItem.objects.filter(pk=item.pk).update(delivered_at=timezone.now())
        self.login(self.customer)
        rid = self.client.post(f"/api/orders/items/{item.id}/return/", {"kind": "refund", "reason": "damaged"}, format="json").data["return"]["id"]
        self.login(self.seller)
        self.client.post(f"/api/seller/returns/{rid}/reject/", {"note": "Used"}, format="json")
        self.assertFalse(ReturnPickup.objects.exists())

    def test_only_the_customer_sees_the_pickup_code(self):
        _, _, rr, p = self.returned()
        self.login(self.customer)
        mine = self.client.get("/api/returns/").data["results"][0]["pickup"]
        self.assertEqual(mine["pickup_code"], p.pickup_code)
        self.login(self.seller)
        theirs = self.client.get("/api/seller/returns/").data["results"][0]["pickup"]
        self.assertNotIn("pickup_code", theirs)
        self.assertEqual(theirs["status"], "awaiting_partner")


class LocalRiderFlowTests(ReverseBase):
    def test_full_trip_then_the_seller_confirms_and_the_rider_is_paid(self):
        _, _, rr, p = self.returned()
        self.login(self.seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rr.id}/received/").status_code, 422)   # not back yet
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/pickups/{p.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.login(self.partner_user)
        mine = self.client.get("/api/delivery/pickups/").data["active"]
        self.assertEqual([x["id"] for x in mine], [p.id])
        self.assertEqual(mine[0]["customer"]["phone"], "9999999999")
        self.assertEqual(self.client.post(f"/api/delivery/pickups/{p.id}/collect/", {"code": "000000" if p.pickup_code != "000000" else "111111"}, format="json").status_code, 422)
        self.assertEqual(self.client.post(f"/api/delivery/pickups/{p.id}/deliver/").status_code, 422)   # not collected yet
        r = self.client.post(f"/api/delivery/pickups/{p.id}/collect/", {"code": p.pickup_code}, format="json")
        self.assertEqual((r.status_code, r.data["status"]), (200, "in_transit"))
        r = self.client.post(f"/api/delivery/pickups/{p.id}/deliver/")
        self.assertEqual((r.status_code, r.data["status"]), (200, "delivered"))
        self.assertGreater(r.data["partner_fee"], 0)
        self.assertTrue(SellerNotification.objects.filter(seller=self.seller, title="Returned item arrived").exists())
        self.login(self.seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rr.id}/received/").status_code, 200)
        # the rider's earnings include the pickup
        self.login(self.partner_user)
        self.assertEqual(self.client.get("/api/delivery/stats/").data["return_pickups"]["count"], 1)

    def test_five_wrong_codes_lock_the_pickup_until_an_admin_resets_it(self):
        _, _, rr, p = self.returned()
        reverse.assign_pickup(p.pk, self.partner.pk)
        self.login(self.partner_user)
        bad = "000000" if p.pickup_code != "000000" else "111111"
        for _ in range(5):
            self.client.post(f"/api/delivery/pickups/{p.id}/collect/", {"code": bad}, format="json")
        r = self.client.post(f"/api/delivery/pickups/{p.id}/collect/", {"code": p.pickup_code}, format="json")
        self.assertEqual(r.status_code, 422)
        self.login(self.admin)
        new = self.client.post(f"/api/admin/delivery/pickups/{p.id}/reset-code/").status_code
        self.assertEqual(new, 200)
        p.refresh_from_db()
        self.login(self.partner_user)
        self.assertEqual(self.client.post(f"/api/delivery/pickups/{p.id}/collect/", {"code": p.pickup_code}, format="json").status_code, 200)

    def test_another_rider_cannot_touch_the_pickup(self):
        _, _, rr, p = self.returned()
        reverse.assign_pickup(p.pk, self.partner.pk)
        self.login(self.rider2)
        self.assertEqual(self.client.post(f"/api/delivery/pickups/{p.id}/collect/", {"code": p.pickup_code}, format="json").status_code, 422)
        self.assertEqual(self.client.get("/api/delivery/pickups/").data["active"], [])

    def test_only_full_admins_can_assign(self):
        _, _, rr, p = self.returned()
        self.login(self.support)
        self.assertEqual(self.client.get("/api/admin/delivery/pickups/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/admin/delivery/pickups/{p.id}/assign/", {"partner_id": self.partner.id}, format="json").status_code, 403)

    def test_auto_assign_gives_it_to_the_nearest_rider(self):
        _, _, rr, p = self.returned()
        _, outcome = reverse.auto_assign_pickup(p.pk)
        self.assertEqual(outcome, "assigned")
        p.refresh_from_db()
        self.assertEqual(p.status, PickupStatus.ASSIGNED)

    def test_the_list_offers_riders_for_a_waiting_pickup(self):
        _, _, rr, p = self.returned()
        self.login(self.admin)
        row = self.client.get("/api/admin/delivery/pickups/").data["results"][0]
        self.assertEqual(row["id"], p.id)
        self.assertEqual({e["id"] for e in row["eligible"]}, {self.partner.id, self.partner2.id})


class FailureTests(ReverseBase):
    def fail(self, p, reason="customer_unavailable", note=""):
        self.login(self.partner_user)
        return self.client.post(f"/api/delivery/pickups/{p.id}/failed/", {"reason": reason, "note": note}, format="json")

    def test_a_failed_attempt_can_be_retried_once_with_a_new_code(self):
        _, _, rr, p = self.returned()
        reverse.assign_pickup(p.pk, self.partner.pk)
        self.assertEqual(self.fail(p, "bogus").status_code, 422)
        self.assertEqual(self.fail(p).status_code, 200)
        p.refresh_from_db()
        old = p.pickup_code
        self.assertEqual((p.status, p.attempts), (PickupStatus.FAILED_ATTEMPT, 1))
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="We couldn't collect your return").exists())
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/pickups/{p.id}/retry/", {}, format="json").status_code, 200)
        p.refresh_from_db()
        self.assertEqual(p.status, PickupStatus.ASSIGNED)
        self.assertNotEqual(p.pickup_code, old)
        self.fail(p)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/pickups/{p.id}/retry/", {}, format="json").status_code, 422)   # two tries are enough

    def test_closing_a_failed_pickup_cancels_the_return_so_nothing_is_refunded(self):
        _, item, rr, p = self.returned()
        reverse.assign_pickup(p.pk, self.partner.pk)
        self.fail(p)
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/pickups/{p.id}/cancel/", {"close_return": True, "note": "Could not reach the customer"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        rr.refresh_from_db()
        self.assertEqual(rr.status, "cancelled")
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="Your return was closed").exists())

    def test_a_pickup_nobody_decided_about_is_closed_by_the_job(self):
        _, _, rr, p = self.returned()
        reverse.assign_pickup(p.pk, self.partner.pk)
        self.fail(p)
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/pickups/{p.id}/retry/", {}, format="json")
        self.fail(p)
        ReturnPickup.objects.filter(pk=p.pk).update(failed_at=timezone.now() - timedelta(hours=49))
        self.assertEqual(reverse.close_stale_failed_pickups(), {"closed": 1})
        rr.refresh_from_db()
        self.assertEqual(rr.status, "cancelled")

    def test_cancelling_the_pickup_but_keeping_the_return_lets_the_seller_confirm_receipt(self):
        _, _, rr, p = self.returned()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/pickups/{p.id}/cancel/", {"close_return": False, "note": "Customer dropped it at the shop"}, format="json")
        self.login(self.seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rr.id}/received/").status_code, 200)


class CourierTests(ReverseBase):
    def far(self):
        order, item, rr, p = self.returned()
        order.latitude, order.longitude = Decimal(str(MUMBAI[0])), Decimal(str(MUMBAI[1]))
        order.save()
        ReturnPickup.objects.filter(pk=p.pk).update(customer_lat=Decimal(str(MUMBAI[0])), customer_lng=Decimal(str(MUMBAI[1])), distance_km=None)
        reverse.prepare_pickup(p.pk)
        p.refresh_from_db()
        return rr, p

    def test_a_far_away_customer_means_a_courier_and_riders_are_refused(self):
        rr, p = self.far()
        self.assertEqual(p.mode, "courier")
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/pickups/{p.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.assertEqual(r.status_code, 422)
        self.assertIn("courier", r.data["message"].lower())

    def test_book_courier_then_record_delivery_then_the_seller_confirms(self):
        rr, p = self.far()
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/pickups/{p.id}/courier/", {"courier_name": "Delhivery", "tracking_number": "DL123456789", "courier_cost": "120"}, format="json")
        self.assertEqual((r.status_code, r.data["status"]), (200, "in_transit"), r.data)
        self.login(self.seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rr.id}/received/").status_code, 422)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/pickups/{p.id}/courier-delivered/").data["status"], "delivered")
        self.assertEqual(self.client.post(f"/api/admin/delivery/pickups/{p.id}/courier-payment/", {"reference": "UTR1"}, format="json").status_code, 200)
        self.login(self.seller)
        self.assertEqual(self.client.post(f"/api/seller/returns/{rr.id}/received/").status_code, 200)
        self.login(self.admin)
        eco = self.client.get("/api/admin/delivery/economics/").data
        self.assertEqual((eco["return_pickups"], eco["return_pickup_cost"]), (1, 120.0))

    def test_courier_needs_a_name_and_tracking_number(self):
        rr, p = self.far()
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/pickups/{p.id}/courier/", {"courier_name": "D"}, format="json").status_code, 422)
