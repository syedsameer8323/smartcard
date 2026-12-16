"""Delivery round 3: support for riders, courier email, verified courier delivery, who pays the rider, live tracking, order confirmation."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.db import transaction
from django.utils import timezone

from adminpanel.models import PlatformSetting, SupportTicket
from delivery import services
from delivery.models import DeliveryPartner, PartnerPayout, Shipment
from delivery.tests import Base
from delivery.tests_zones import MUMBAI, ZoneBase
from shop.models import CustomerNotification, OrderItem
from shop.serializers import BusinessError
from shop.views import finalize_online_payment
from users.models import Role, User

PROOF = "https://res.cloudinary.com/demo/image/upload/proof.jpg"
FORM = {"courier_name": "Delhivery", "tracking_number": "DL123456789", "tracking_url": "https://track.example/DL123456789"}


class OrderConfirmationTests(Base):
    def test_a_paid_order_stays_pending_until_the_seller_confirms_it(self):
        order, item = self.make_order(method="razorpay", payment_status="pending", status="pending")
        with transaction.atomic():
            finalize_online_payment(order, "pay_123")
        order.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(order.payment_status, "paid")
        self.assertEqual(item.status, "pending")            # not confirmed by the payment code
        self.assertIsNone(item.confirmed_at)
        self.login(self.seller)
        self.assertEqual(self.client.patch(f"/api/seller/orders/{item.id}/", {"status": "confirmed"}, format="json").status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.status, "confirmed")
        self.assertIsNotNone(item.confirmed_at)             # the seller's click stamps the time and emails the customer


class SupportTests(Base):
    def test_a_delivery_partner_can_raise_and_follow_a_ticket(self):
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk)
        self.login(self.partner_user)
        r = self.client.post("/api/support/tickets/", {"subject": "Customer not answering", "message": "I have waited 15 minutes at the gate.", "category": "delivery", "order_id": s.order_id}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["category"], r.data["user_role"], r.data["order_id"]), ("delivery", "delivery", s.order_id))
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="New support request").exists())
        self.assertEqual(len(self.client.get("/api/support/tickets/").data), 1)
        other = User.objects.create_user("o@x.com", "Pass!word123", name="Other", role=Role.DELIVERY)
        DeliveryPartner.objects.create(user=other, phone="9111111111")
        self.login(other)
        r = self.client.post("/api/support/tickets/", {"subject": "Not mine", "message": "This is not my order at all.", "order_id": s.order_id}, format="json")
        self.assertEqual(r.status_code, 422)                 # can only link orders they deliver
        self.login(self.admin)
        tid = SupportTicket.objects.get().pk
        self.assertEqual(self.client.get("/api/admin/tickets/?role=delivery").data["count"], 1)
        self.client.post(f"/api/admin/tickets/{tid}/reply/", {"body": "Please call the customer and wait 5 more minutes."}, format="json")
        n = CustomerNotification.objects.get(user=self.partner_user, title="Support replied to your request")
        self.assertEqual(n.link, "/delivery/help")


class CourierEmailAndVerificationTests(ZoneBase):
    def far(self):
        s = self.far_shipment()
        self.login(self.seller)
        exp = (timezone.localdate() + timedelta(days=5)).isoformat()
        with self.captureOnCommitCallbacks(execute=True):
            self.login(self.admin)
            r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", {**FORM, "expected_delivery": exp}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        return s, exp

    def test_the_customer_gets_an_email_with_the_courier_details(self):
        s, exp = self.far()
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, [self.customer.email])
        for text in ("Delhivery", "DL123456789", "https://track.example/DL123456789", s.order.code, "Items in this shipment"):
            self.assertIn(text, msg.subject + msg.body)

    def test_a_failing_mail_server_never_blocks_shipping(self):
        s = self.far_shipment()
        self.login(self.seller)
        with mock.patch("delivery.emails.send_email", side_effect=OSError("smtp down")), self.captureOnCommitCallbacks(execute=True):
            self.login(self.admin)
            r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", FORM, format="json")
        self.assertEqual(r.data["status"], "in_transit")

    def test_the_seller_cannot_complete_a_courier_delivery_alone(self):
        s, _ = self.far()
        self.login(self.admin)
        url = f"/api/admin/delivery/shipments/{s.id}/courier-claim/"
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 422)                              # proof is required
        self.assertEqual(self.client.post(url, {"proof_url": "http://insecure/p.jpg"}, format="json").status_code, 422)
        r = self.client.post(url, {"proof_url": PROOF, "note": "Signed by Mr Rao"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["status"], "in_transit")                                                         # still not delivered
        self.assertEqual(r.data["claim"]["note"], "Signed by Mr Rao")
        self.assertEqual(r.data["claim"]["proof_url"], PROOF)
        self.assertEqual(self.client.post(url, {"proof_url": PROOF}, format="json").status_code, 422)            # no double claims
        self.assertEqual(OrderItem.objects.get(shipments=s).status, "shipped")
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="Did you receive your order?").exists())

    def test_the_customer_confirms_and_it_completes(self):
        s, _ = self.far()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-claim/", {"proof_url": PROOF}, format="json")
        stranger = User.objects.create_user("x@x.com", "Pass!word123", name="X", role=Role.CUSTOMER)
        self.login(stranger)
        self.assertEqual(self.client.post(f"/api/orders/shipments/{s.id}/confirm-courier/", {}, format="json").status_code, 422)
        self.login(self.customer)
        self.assertEqual(self.client.post(f"/api/orders/shipments/{s.id}/confirm-courier/", {}, format="json").status_code, 200)
        s.refresh_from_db()
        self.assertEqual((s.status, s.partner_fee), ("delivered", 0))
        self.assertEqual(OrderItem.objects.get(shipments=s).status, "delivered")

    def test_a_dispute_goes_to_an_admin_who_can_reject_the_claim(self):
        s, _ = self.far()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-claim/", {"proof_url": PROOF}, format="json")
        self.login(self.customer)
        self.assertEqual(self.client.post(f"/api/orders/shipments/{s.id}/dispute-courier/", {"reason": "x"}, format="json").status_code, 422)
        self.assertEqual(self.client.post(f"/api/orders/shipments/{s.id}/dispute-courier/", {"reason": "Nothing has arrived yet"}, format="json").status_code, 200)
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Courier delivery disputed").exists())
        self.assertEqual(services.finalize_due_courier_claims(), 0)                                              # disputes never auto-complete
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/resolve-courier/", {"outcome": "not_delivered", "note": "Courier shows attempted only"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["status"], r.data["claim"]), ("in_transit", None))
        self.login(self.seller)                                                                                    # the seller may claim again with better proof
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-claim/", {"proof_url": PROOF}, format="json").status_code, 200)

    def test_unanswered_claims_complete_by_themselves_after_three_days(self):
        s, _ = self.far()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-claim/", {"proof_url": PROOF}, format="json")
        self.assertEqual(services.finalize_due_courier_claims(), 0)
        Shipment.objects.filter(pk=s.pk).update(delivery_claimed_at=timezone.now() - timedelta(days=3, minutes=1))
        self.login(self.customer)
        self.client.get(f"/api/orders/{s.order_id}/tracking/")                                                     # opening the tracking page settles it
        s.refresh_from_db()
        self.assertEqual(s.status, "delivered")


class WhoPaysTests(Base):
    def own_rider(self, email="own@x.com"):
        """A rider that belongs to one seller. Sellers can no longer create them, but old ones may still exist in the database."""
        user = User.objects.create_user(email, "Str0ng!Pass#99", name="Own Rider", role=Role.DELIVERY)
        return DeliveryPartner.objects.create(user=user, phone="9222222222", seller=self.seller, approval="approved", base_lat=17.44, base_lng=78.35)
    def deliver(self, partner, s):
        Shipment.objects.filter(pk=s.pk).update(status="out_for_delivery", partner=partner)
        s.refresh_from_db()
        with mock.patch("delivery.services.secrets.compare_digest", return_value=True):
            services.complete_delivery(s.pk, partner.user, s.delivery_otp)
        s.refresh_from_db()
        return s

    def test_smartcart_pays_its_riders_and_never_assigns_a_sellers_private_rider(self):
        _, _, s1 = self.ship()
        services.assign_partner(s1.pk, self.partner.pk)
        s1.refresh_from_db()
        self.assertEqual(s1.managed_by, "platform")
        s1 = self.deliver(self.partner, s1)
        self.assertEqual(s1.partner_fee, PlatformSetting.load().delivery_partner_fee)

        own = self.own_rider()
        _, _, s2 = self.ship()
        with self.assertRaises(BusinessError) as ctx:
            services.assign_partner(s2.pk, own.pk, override=True)
        self.assertIn("private rider", str(ctx.exception))
    def test_a_sellers_private_riders_are_not_offered_for_assignment(self):
        self.own_rider()
        _, _, s = self.ship()
        self.login(self.admin)
        names = [p["name"] for p in self.client.get("/api/admin/delivery/shipments/").data["results"][0]["eligible_partners"]]
        self.assertNotIn("Own Rider", names)
        self.assertNotIn("Own Rider", [p["name"] for p in self.client.get("/api/admin/delivery/partners/").data])
    def test_admin_records_payouts_but_never_more_than_is_owed(self):
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk)
        s.refresh_from_db()
        self.deliver(self.partner, s)
        self.login(self.admin)
        row = next(p for p in self.client.get("/api/admin/delivery/partners/").data if p["id"] == self.partner.id)
        self.assertEqual((row["earned"], row["paid"], row["owed"]), (40.0, 0.0, 40.0))
        url = f"/api/admin/delivery/partners/{self.partner.id}/payouts/"
        self.assertEqual(self.client.post(url, {"amount": "100"}, format="json").status_code, 422)
        self.assertEqual(self.client.post(url, {"amount": "0"}, format="json").status_code, 422)
        self.assertEqual(self.client.post(url, {"amount": "30", "reference": "UPI-1"}, format="json").status_code, 201)
        self.assertEqual(PartnerPayout.objects.get().amount, Decimal("30.00"))
        self.login(self.partner_user)
        stats = self.client.get("/api/delivery/stats/").data
        self.assertEqual((stats["balance"]["earned"], stats["balance"]["paid"], stats["balance"]["owed"]), (40.0, 30.0, 10.0))
        self.assertEqual(stats["payouts"][0]["reference"], "UPI-1")
        self.login(self.support)
        self.assertEqual(self.client.post(url, {"amount": "5"}, format="json").status_code, 403)

    def test_sellers_cannot_create_or_manage_riders_any_more(self):
        self.login(self.seller)
        r = self.client.post("/api/seller/riders/", {"name": "Own Rider", "email": "own@x.com", "phone": "9222222222", "password": "Str0ng!Pass#99"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get("/api/seller/riders/").status_code, 404)

class LiveTrackingTests(Base):
    def start(self):
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk)
        services.start_delivery(s.pk, self.partner_user)
        return s

    def test_the_partners_gps_reaches_the_customer_map(self):
        s = self.start()
        self.login(self.partner_user)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.pk}/ping/", {"lat": 17.4300, "lng": 78.4100, "accuracy": 12}, format="json").status_code, 200)
        Shipment.objects.filter(pk=s.pk).update(last_ping_at=timezone.now() - timedelta(seconds=30))
        self.client.post(f"/api/delivery/shipments/{s.pk}/ping/", {"lat": 17.4310, "lng": 78.4110, "accuracy": 8}, format="json")
        self.login(self.customer)
        r = self.client.get(f"/api/orders/{s.order_id}/tracking/")
        self.assertEqual(r.status_code, 200)
        ship = r.data["shipments"][0]
        self.assertEqual((ship["location"], ship["accuracy_m"]), ({"lat": 17.431, "lng": 78.411}, 8.0))
        self.assertEqual(len(ship["trail"]), 2)
        self.assertIsNotNone(ship["last_ping_at"])
        self.assertIsNotNone(ship["eta"])
        self.assertIn("no-store", r["Cache-Control"])

    def test_a_useless_gps_fix_is_rejected_instead_of_showing_the_wrong_street(self):
        s = self.start()
        self.login(self.partner_user)
        r = self.client.post(f"/api/delivery/shipments/{s.pk}/ping/", {"lat": 17.3, "lng": 78.3, "accuracy": 8000}, format="json")
        self.assertEqual(r.status_code, 422)
        self.assertIn("too weak", r.data["message"])
        s.refresh_from_db()
        self.assertIsNone(s.last_lat)

    def test_pings_before_the_delivery_starts_or_with_bad_numbers_are_refused(self):
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk)
        self.login(self.partner_user)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.pk}/ping/", {"lat": 17.4, "lng": 78.4}, format="json").status_code, 422)
        services.start_delivery(s.pk, self.partner_user)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.pk}/ping/", {"lat": "abc", "lng": 78.4}, format="json").status_code, 422)


class RouteFallbackTests(ZoneBase):
    def test_route_preview_works_before_the_rider_shares_a_location(self):
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk)
        self.login(self.partner_user)
        route = {"provider": "osrm", "distance_m": 3000, "duration_s": 500, "geometry": [[17.4, 78.4], [17.45, 78.38]], "steps": [], "legs": []}
        with mock.patch("delivery.partner_views.routing.get_route", return_value=route) as get:
            r = self.client.get(f"/api/delivery/shipments/{s.pk}/route/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(len(get.call_args.args[0]), 2)                                  # pickup -> drop preview
        self.assertTrue(r.data["preview"])
        self.assertIn("dir_action=navigate", r.data["google_maps_url"])
