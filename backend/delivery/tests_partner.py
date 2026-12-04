"""Delivery partner round: apply + approval, forced password change, remembered phones, route, earnings, history."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone
from rest_framework.test import APITestCase

from adminpanel.tests_phase2 import PASSWORD, make_order
from catalog.models import Category, Product
from delivery.models import DeliveryPartner, PartnerApproval, Shipment
from shop.models import CustomerNotification
from users.models import Role, SellerProfile, SellerStatus, TrustedDevice, User
from users.trusted import issue_device_token, valid_device

LOGIN = "/api/auth/login/"
APPLY = {"name": "Ravi Kumar", "email": "ravi@x.com", "phone": "9876543210", "vehicle_type": "bike", "vehicle_number": "ts09ab1234", "password": "Str0ng!Pass#99"}


class Base(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin@x.com", PASSWORD, name="Admin", role=Role.ADMIN)
        self.cust = User.objects.create_user("c@x.com", PASSWORD, name="Cust", role=Role.CUSTOMER)
        self.seller = User.objects.create_user("s@x.com", PASSWORD, name="Seller", role=Role.SELLER)
        SellerProfile.objects.create(user=self.seller, store_name="Shop", status=SellerStatus.APPROVED)
        self.rider = User.objects.create_user("rider@x.com", PASSWORD, name="Rider", role=Role.DELIVERY)
        self.partner = DeliveryPartner.objects.create(user=self.rider, phone="9000000000")
        cat = Category.objects.create(name="G", slug="g")
        self.product = Product.objects.create(seller=self.seller, category=cat, name="Phone", price=Decimal("100.00"), stock=10)

    def shipment(self, status="assigned", **extra):
        order, _ = make_order(self.cust, self.seller, self.product, status="shipped")
        return Shipment.objects.create(order=order, seller=self.seller, partner=self.partner, status=status, delivery_otp="123456",
                                       dest_lat=Decimal("17.4500"), dest_lng=Decimal("78.3800"), pickup_lat=Decimal("17.4000"), pickup_lng=Decimal("78.4000"), **extra)


class ApplicationTests(Base):
    def test_public_application_is_pending_and_cannot_work_until_approved(self):
        r = self.client.post("/api/delivery/apply/", APPLY, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        u = User.objects.get(email="ravi@x.com")
        p = DeliveryPartner.objects.get(user=u)
        self.assertEqual((u.role, p.approval, p.is_available, p.vehicle_number), (Role.DELIVERY, PartnerApproval.PENDING, False, "TS09AB1234"))
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="New delivery partner application").exists())

        self.client.force_authenticate(u)
        self.assertEqual(self.client.get("/api/delivery/me/").data["approval"], "pending")      # can see their status
        self.assertEqual(self.client.get("/api/delivery/shipments/").status_code, 403)          # cannot work yet
        self.assertEqual(self.client.patch("/api/delivery/me/", {"is_available": True}, format="json").status_code, 422)

        self.client.force_authenticate(self.admin)
        r = self.client.patch(f"/api/admin/delivery/partners/{p.pk}/", {"approval": "approved"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(CustomerNotification.objects.filter(user=u, title="Your delivery partner application was approved").exists())
        self.client.force_authenticate(u)
        self.assertEqual(self.client.get("/api/delivery/shipments/").status_code, 200)

    def test_application_validation_and_duplicates(self):
        for bad in ({"phone": "12"}, {"email": "nope"}, {"vehicle_type": "jet"}, {"password": "123"}, {"email": "rider@x.com"}, {"name": ""}):
            self.assertIn(self.client.post("/api/delivery/apply/", {**APPLY, **bad}, format="json").status_code, (400, 422), bad)
        self.assertEqual(User.objects.filter(email="ravi@x.com").count(), 0)

    def test_pending_partners_cannot_be_assigned_deliveries(self):
        self.partner.approval = PartnerApproval.PENDING
        self.partner.save()
        order, _ = make_order(self.cust, self.seller, self.product, status="processing")
        s = Shipment.objects.create(order=order, seller=self.seller, status="awaiting_partner", delivery_otp="111111")
        self.client.force_authenticate(self.seller)
        r = self.client.post(f"/api/seller/shipments/{s.pk}/assign/", {"partner_id": self.partner.pk}, format="json")
        self.assertIn(r.status_code, (400, 422))
        self.assertNotIn(self.partner.pk, [p["id"] for p in self.client.get("/api/seller/pickup/").data.get("partners", [])])


class PasswordAndDeviceTests(Base):
    def test_admin_created_partner_must_set_a_new_password_first(self):
        self.client.force_authenticate(self.admin)
        r = self.client.post("/api/admin/delivery/partners/", {"name": "New Rider", "email": "new@x.com", "phone": "9123456789", "password": "Temp!Pass#771"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        rider = User.objects.get(email="new@x.com")
        self.assertTrue(DeliveryPartner.objects.get(user=rider).must_change_password)
        self.client.force_authenticate(rider)
        self.assertEqual(self.client.get("/api/delivery/shipments/").status_code, 403)
        self.assertTrue(self.client.get("/api/delivery/me/").data["must_change_password"])
        r = self.client.post("/api/auth/change-password/", {"current_password": "Temp!Pass#771", "new_password": "Brand!New#4521", "confirm_password": "Brand!New#4521"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(DeliveryPartner.objects.get(user=rider).must_change_password)
        self.assertEqual(self.client.get("/api/delivery/shipments/").status_code, 200)

    def test_remembered_phone_skips_the_emailed_code_for_riders_only(self):
        token = issue_device_token(self.rider, None)
        self.assertTrue(valid_device(self.rider, token))
        self.assertFalse(valid_device(self.rider, "wrong"))
        self.assertFalse(TrustedDevice.objects.filter(token_hash=token).exists())              # only the hash is stored
        r = self.client.post(LOGIN, {"email": "rider@x.com", "password": PASSWORD, "device_token": token}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(r.data["otp_required"])
        self.assertIn("access", r.data)
        r = self.client.post(LOGIN, {"email": "rider@x.com", "password": "bad-password", "device_token": token}, format="json")
        self.assertNotEqual(r.status_code, 200)
        self.assertNotIn("access", r.data)
        self.assertIsNone(issue_device_token(self.cust, None))                                 # customers never get one

    def test_expired_devices_and_password_change_end_remembered_phones(self):
        token = issue_device_token(self.rider, None)
        TrustedDevice.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertFalse(valid_device(self.rider, token))
        token = issue_device_token(self.rider, None)
        self.client.force_authenticate(self.rider)
        self.client.post("/api/auth/change-password/", {"current_password": PASSWORD, "new_password": "Brand!New#4521", "confirm_password": "Brand!New#4521"}, format="json")
        self.assertFalse(TrustedDevice.objects.filter(user=self.rider).exists())


class RouteTests(Base):
    ROUTE = {"provider": "osrm", "distance_m": 4200, "duration_s": 660, "geometry": [[17.4, 78.4], [17.45, 78.38]], "steps": [], "legs": []}

    def test_route_goes_via_pickup_until_the_parcel_is_collected(self):
        s = self.shipment("assigned")
        self.client.force_authenticate(self.rider)
        with mock.patch("delivery.partner_views.routing.get_route", return_value=self.ROUTE) as get:
            r = self.client.get(f"/api/delivery/shipments/{s.pk}/route/?lat=17.38&lng=78.42")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["stage"], "to_pickup")
        self.assertEqual(len(get.call_args.args[0]), 3)                                         # you -> pickup -> customer
        self.assertIn("waypoints=17.4,78.4", r.data["google_maps_url"])
        self.assertIn("destination=17.45,78.38", r.data["google_maps_url"])
        self.assertNotIn("waze", r.data["google_maps_url"])
        s.status = "out_for_delivery"
        s.save()
        with mock.patch("delivery.partner_views.routing.get_route", return_value=self.ROUTE) as get:
            r = self.client.get(f"/api/delivery/shipments/{s.pk}/route/?lat=17.38&lng=78.42")
        self.assertEqual((r.data["stage"], len(get.call_args.args[0])), ("to_customer", 2))

    def test_other_partners_and_finished_deliveries_are_refused(self):
        s = self.shipment("delivered")
        self.client.force_authenticate(self.rider)
        self.assertEqual(self.client.get(f"/api/delivery/shipments/{s.pk}/route/").status_code, 422)
        other = User.objects.create_user("o@x.com", PASSWORD, name="Other", role=Role.DELIVERY)
        DeliveryPartner.objects.create(user=other, phone="9111111111")
        s2 = self.shipment("out_for_delivery")
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(f"/api/delivery/shipments/{s2.pk}/route/").status_code, 404)
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.get(f"/api/delivery/shipments/{s2.pk}/route/").status_code, 403)

    def test_straight_line_estimate_is_used_when_routing_is_down(self):
        s = self.shipment("out_for_delivery")
        self.client.force_authenticate(self.rider)
        with mock.patch("delivery.routing.urllib.request.urlopen", side_effect=OSError("offline")):
            r = self.client.get(f"/api/delivery/shipments/{s.pk}/route/?lat=17.40&lng=78.40")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["provider"], "estimate")
        self.assertGreater(r.data["distance_m"], 0)


class EarningsTests(Base):
    def test_stats_and_history(self):
        now = timezone.now()
        a, b, c = self.shipment("delivered"), self.shipment("delivered"), self.shipment("delivered")
        Shipment.objects.filter(pk=a.pk).update(delivered_at=now, partner_fee=Decimal("40.00"))
        Shipment.objects.filter(pk=b.pk).update(delivered_at=now - timedelta(days=2), partner_fee=Decimal("40.00"))
        Shipment.objects.filter(pk=c.pk).update(delivered_at=now - timedelta(days=40), partner_fee=Decimal("35.00"), updated_at=now - timedelta(days=40))
        self.shipment("out_for_delivery")
        self.client.force_authenticate(self.rider)
        d = self.client.get("/api/delivery/stats/").data
        self.assertEqual((d["today"]["deliveries"], d["today"]["earnings"]), (1, 40.0))
        self.assertEqual((d["week"]["deliveries"], d["week"]["earnings"]), (2, 80.0))
        self.assertEqual((d["all_time"]["deliveries"], d["all_time"]["earnings"]), (3, 115.0))
        self.assertEqual((len(d["week"]["days"]), d["active"]), (7, 1))
        self.assertGreater(d["today"]["cash"], 0)                                               # make_order orders are cash on delivery
        h = self.client.get("/api/delivery/history/?range=7d").data
        self.assertEqual(h["count"], 2)
        self.assertEqual(self.client.get("/api/delivery/history/").data["count"], 3)

    def test_admin_can_set_the_fee_and_it_is_validated(self):
        self.client.force_authenticate(self.admin)
        url = "/api/admin/settings/"
        cur = self.client.get(url).data
        ok = self.client.put(url, {**{k: cur[k] for k in ("shipping_fee", "free_shipping_above", "gst_percent", "return_window_days")}, "delivery_partner_fee": "55.00"}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        bad = self.client.put(url, {**{k: cur[k] for k in ("shipping_fee", "free_shipping_above", "gst_percent", "return_window_days")}, "delivery_partner_fee": "99999"}, format="json")
        self.assertIn(bad.status_code, (400, 422))
