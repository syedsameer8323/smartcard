"""Local riders vs courier, rider working areas, parcels with no map pin, courier shipping."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from delivery import services
from delivery.models import DeliveryPartner, Shipment, ShipmentMode, ShipmentStatus
from delivery.tests import DEST, PICKUP, Base
from shop.models import CustomerNotification
from shop.serializers import BusinessError
from users.models import Role, User

HYDERABAD = (17.3850, 78.4867)
MUMBAI = (19.0760, 72.8777)


class ZoneBase(Base):
    def far_shipment(self):
        """A parcel from the seller (Hyderabad) to a customer in Mumbai, with a pinned destination."""
        order, item = self.make_order()
        order.latitude, order.longitude = Decimal(str(MUMBAI[0])), Decimal(str(MUMBAI[1]))
        order.save()
        self.login(self.seller)
        self.client.patch(f"/api/seller/orders/{item.id}/", {"status": "shipped"}, format="json")
        s = Shipment.objects.get(order=order)
        services.prepare_shipment(s.pk)  # normally runs right after the seller marks it shipped
        s.refresh_from_db()
        return s


class DistanceAndModeTests(ZoneBase):
    def test_a_parcel_going_to_another_state_becomes_a_courier_shipment(self):
        s = self.far_shipment()
        self.assertEqual(s.mode, ShipmentMode.COURIER)
        self.assertGreater(float(s.distance_km), 400)

    def test_a_local_parcel_stays_local(self):
        _, _, s = self.ship()
        services.prepare_shipment(s.pk)
        s.refresh_from_db()
        self.assertEqual(s.mode, ShipmentMode.LOCAL)
        self.assertLess(float(s.distance_km), 15)

    def test_riders_cannot_be_assigned_a_courier_parcel_not_even_by_an_admin(self):
        s = self.far_shipment()
        self.login(self.seller)
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.assertEqual(r.status_code, 422)
        self.assertIn("courier", r.data["message"].lower())
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json").status_code, 422)

    def test_a_parcel_assigned_before_we_knew_the_distance_is_released(self):
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk, override=True)
        Shipment.objects.filter(pk=s.pk).update(dest_lat=Decimal(str(MUMBAI[0])), dest_lng=Decimal(str(MUMBAI[1])), distance_km=None)
        services.prepare_shipment(s.pk)
        s.refresh_from_db()
        self.assertEqual((s.mode, s.status, s.partner_id), (ShipmentMode.COURIER, ShipmentStatus.AWAITING_PARTNER, None))


class WorkingAreaTests(ZoneBase):
    def test_only_riders_working_near_the_pickup_are_offered_and_auto_assigned(self):
        far = User.objects.create_user("far@x.com", "Pass!word123", name="Mumbai Rider", role=Role.DELIVERY)
        DeliveryPartner.objects.create(user=far, phone="9000000009", base_lat=Decimal(str(MUMBAI[0])), base_lng=Decimal(str(MUMBAI[1])))
        unset = User.objects.create_user("unset@x.com", "Pass!word123", name="No Area", role=Role.DELIVERY)
        DeliveryPartner.objects.create(user=unset, phone="9000000008")
        _, _, s = self.ship()
        self.login(self.admin)
        listed = self.client.get("/api/admin/delivery/shipments/").data["results"][0]["eligible_partners"]
        names = [p["name"] for p in listed]
        self.assertIn("Ravi", names)
        self.assertNotIn("Mumbai Rider", names)
        self.assertNotIn("No Area", names)
        self.assertIsNotNone(listed[0]["distance_km"])
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/auto-assign/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["outcome"], "assigned")
        s.refresh_from_db()
        self.assertIn(s.partner.user.name, ("Ravi", "Ravi Two"))   # both sit at the pickup point; either is right
        self.assertEqual(s.status, ShipmentStatus.ASSIGNED)

    def test_with_nobody_in_range_auto_assign_asks_for_a_courier(self):
        DeliveryPartner.objects.update(base_lat=Decimal(str(MUMBAI[0])), base_lng=Decimal(str(MUMBAI[1])))
        _, _, s = self.ship()
        self.login(self.admin)
        data = self.client.get("/api/admin/delivery/shipments/").data["results"][0]
        self.assertTrue(data["needs_courier"])
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/auto-assign/", {}, format="json")
        self.assertEqual((r.status_code, r.data["outcome"]), (200, "no_partner"))
        self.assertIn("courier", r.data["message"].lower())
        s.refresh_from_db()
        self.assertEqual(s.status, ShipmentStatus.AWAITING_PARTNER)

    def test_services_refuse_a_rider_outside_their_working_area_unless_overridden(self):
        far = User.objects.create_user("far@x.com", "Pass!word123", name="Mumbai Rider", role=Role.DELIVERY)
        far_partner = DeliveryPartner.objects.create(user=far, phone="9000000009", base_lat=Decimal(str(MUMBAI[0])), base_lng=Decimal(str(MUMBAI[1])))
        unset = User.objects.create_user("unset@x.com", "Pass!word123", name="No Area", role=Role.DELIVERY)
        unset_partner = DeliveryPartner.objects.create(user=unset, phone="9000000008")
        _, _, s = self.ship()
        with self.assertRaises(BusinessError) as ctx:
            services.assign_partner(s.pk, far_partner.pk)
        self.assertIn("km away", str(ctx.exception))
        with self.assertRaises(BusinessError) as ctx:
            services.assign_partner(s.pk, unset_partner.pk)
        self.assertIn("working area", str(ctx.exception))
        self.assertEqual(services.assign_partner(s.pk, self.partner.pk).status, ShipmentStatus.ASSIGNED)
    def test_admin_can_override_the_area_check(self):
        far = User.objects.create_user("far@x.com", "Pass!word123", name="Mumbai Rider", role=Role.DELIVERY)
        far_partner = DeliveryPartner.objects.create(user=far, phone="9000000009", base_lat=Decimal(str(MUMBAI[0])), base_lng=Decimal(str(MUMBAI[1])))
        _, _, s = self.ship()
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": far_partner.id}, format="json").status_code, 200)

    def test_partner_sets_the_area_by_location_or_pin_code(self):
        self.login(self.partner_user)
        r = self.client.patch("/api/delivery/me/area/", {"lat": 17.5, "lng": 78.4, "label": "Kukatpally", "radius_km": 15}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["base_label"], r.data["radius_km"], r.data["area_set"]), ("Kukatpally", 15, True))
        with mock.patch("delivery.views.geocode_address", return_value=(17.45, 78.38)):
            r = self.client.patch("/api/delivery/me/area/", {"pincode": "500081"}, format="json")
        self.assertEqual((r.status_code, r.data["base_label"]), (200, "PIN 500081"))
        self.assertEqual(self.client.patch("/api/delivery/me/area/", {"lat": 17.5, "lng": 78.4, "radius_km": 500}, format="json").status_code, 422)
        self.assertEqual(self.client.patch("/api/delivery/me/area/", {}, format="json").status_code, 422)
        with mock.patch("delivery.views.geocode_address", return_value=None):
            self.assertEqual(self.client.patch("/api/delivery/me/area/", {"pincode": "999999"}, format="json").status_code, 422)


class MissingMapPinTests(ZoneBase):
    def test_an_order_without_a_pin_is_looked_up_from_its_address(self):
        _, _, s = self.ship(pin=False)
        self.assertIsNone(s.dest_lat)
        with mock.patch("delivery.services.geocode_address", return_value=(17.45, 78.38)):
            services.prepare_shipment(s.pk)
        s.refresh_from_db()
        self.assertEqual((float(s.dest_lat), s.dest_source), (17.45, "geocoded"))
        self.assertIsNotNone(s.distance_km)

    def test_route_still_works_when_the_address_cannot_be_found(self):
        _, _, s = self.ship(pin=False)
        Shipment.objects.filter(pk=s.pk).update(partner=self.partner, status="out_for_delivery", dest_address="12 Rose Street, Hyderabad 500001")
        self.login(self.partner_user)
        with mock.patch("delivery.services.geocode_address", return_value=None):
            r = self.client.get(f"/api/delivery/shipments/{s.pk}/route/?lat=17.4&lng=78.4")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["provider"], r.data["geometry"]), ("none", []))
        self.assertIn("destination=12%20Rose%20Street", r.data["google_maps_url"])
        self.assertIn("no pinned map location", r.data["message"])

    def test_route_flags_a_location_that_was_found_from_the_address(self):
        _, _, s = self.ship(pin=False)
        Shipment.objects.filter(pk=s.pk).update(partner=self.partner, status="out_for_delivery")
        self.login(self.partner_user)
        route = {"provider": "osrm", "distance_m": 3000, "duration_s": 500, "geometry": [[17.4, 78.4], [17.45, 78.38]], "steps": [], "legs": []}
        with mock.patch("delivery.services.geocode_address", return_value=(17.45, 78.38)), mock.patch("delivery.partner_views.routing.get_route", return_value=route):
            r = self.client.get(f"/api/delivery/shipments/{s.pk}/route/?lat=17.4&lng=78.4")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["approximate"])
        self.assertIn("slightly off", r.data["message"])
        self.assertIn("destination=17.45,78.38", r.data["google_maps_url"])


class CourierTests(ZoneBase):
    FORM = {"courier_name": "Delhivery", "tracking_number": "DL123456789", "tracking_url": "https://track.example/DL123456789"}

    def test_seller_ships_a_far_parcel_with_a_courier(self):
        s = self.far_shipment()
        self.login(self.seller)
        exp = (timezone.localdate() + timedelta(days=4)).isoformat()
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", {**self.FORM, "expected_delivery": exp}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["status"], r.data["mode"], r.data["managed_by"], r.data["courier"]["name"], r.data["courier"]["tracking_number"]),
                         ("in_transit", "courier", "courier", "Delhivery", "DL123456789"))
        self.assertTrue(CustomerNotification.objects.filter(user=self.customer, title="Your order is on its way by courier").exists())

    def test_validation_and_permissions(self):
        s = self.far_shipment()
        self.login(self.admin)
        for bad in ({"courier_name": ""}, {"tracking_number": "1"}, {"tracking_url": "javascript:alert(1)"}, {"expected_delivery": "2001-01-01"}, {"expected_delivery": "soon"}, {"courier_cost": "abc"}):
            self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", {**self.FORM, **bad}, format="json").status_code, 422, bad)
        for user in (self.seller, self.customer, self.support):   # only a full admin books couriers
            self.login(user)
            self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", self.FORM, format="json").status_code, 403)
    def test_a_local_parcel_can_also_go_by_courier_and_frees_the_rider(self):
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk)
        self.login(self.seller)
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", self.FORM, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        s.refresh_from_db()
        self.assertEqual((s.mode, s.partner_id), (ShipmentMode.COURIER, None))
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", self.FORM, format="json").status_code, 422)  # already left

    def test_only_in_transit_parcels_can_be_marked_delivered_and_admin_can_do_it(self):
        s = self.far_shipment()
        self.login(self.seller)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-claim/", {"proof_url": "https://img.example/p.jpg"}, format="json").status_code, 422)  # not shipped yet
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", self.FORM, format="json")
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-delivered/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["status"], "delivered")
        self.login(self.support)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", self.FORM, format="json").status_code, 403)

    def test_customer_tracking_shows_the_courier_details(self):
        s = self.far_shipment()
        self.login(self.seller)
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", self.FORM, format="json")
        self.login(self.customer)
        data = self.client.get(f"/api/orders/{s.order_id}/tracking/").data
        self.assertEqual(data["shipments"][0]["courier"]["tracking_number"], "DL123456789")
        self.assertIsNone(data["shipments"][0]["delivery_otp"])

    def test_admin_settings_distance_is_validated(self):
        self.login(self.admin)
        cur = self.client.get("/api/admin/settings/").data
        base = {k: cur[k] for k in ("shipping_fee", "free_shipping_above", "gst_percent", "return_window_days")}
        self.assertEqual(self.client.put("/api/admin/settings/", {**base, "local_delivery_km": 60}, format="json").status_code, 200)
        self.assertEqual(self.client.put("/api/admin/settings/", {**base, "local_delivery_km": 1}, format="json").status_code, 422)
