from decimal import Decimal

from django.test import override_settings
from rest_framework.test import APITestCase

from adminpanel.models import AdminAccess, AdminLevel
from catalog.models import Category, Product
from delivery.geo import estimate_eta, haversine_km
from delivery.models import DeliveryPartner, LocationPing, Shipment, ShipmentStatus
from shop.models import Order, OrderItem
from users.models import Role, SellerProfile, SellerStatus, User

PASSWORD = "Pass!word123"
PICKUP = (17.4400, 78.3500)
DEST = (17.4948, 78.3996)


class Base(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin@x.com", PASSWORD, name="Admin", role=Role.ADMIN)
        self.support = User.objects.create_user("support@x.com", PASSWORD, name="Support", role=Role.ADMIN)
        AdminAccess.objects.create(user=self.support, level=AdminLevel.SUPPORT)
        self.customer = User.objects.create_user("cust@x.com", PASSWORD, name="Cust", role=Role.CUSTOMER)
        self.other = User.objects.create_user("other@x.com", PASSWORD, name="Other", role=Role.CUSTOMER)
        self.seller = User.objects.create_user("sell@x.com", PASSWORD, name="Seller", role=Role.SELLER)
        SellerProfile.objects.create(
            user=self.seller, store_name="Shop", status=SellerStatus.APPROVED,
            pickup_address="Shop, Madhapur", pickup_lat=PICKUP[0], pickup_lng=PICKUP[1],
        )
        self.partner_user = User.objects.create_user("rider@x.com", PASSWORD, name="Ravi", role=Role.DELIVERY)
        self.partner = DeliveryPartner.objects.create(user=self.partner_user, phone="9876543210", base_lat=PICKUP[0], base_lng=PICKUP[1])
        self.rider2 = User.objects.create_user("rider2@x.com", PASSWORD, name="Ravi Two", role=Role.DELIVERY)
        self.partner2 = DeliveryPartner.objects.create(user=self.rider2, phone="9876543211", base_lat=PICKUP[0], base_lng=PICKUP[1])
        cat = Category.objects.create(name="Gadgets", slug="gadgets")
        self.product = Product.objects.create(seller=self.seller, category=cat, name="Phone", price=Decimal("100.00"), stock=10)

    def make_order(self, method="cod", payment_status="cod_pending", status="processing", pin=True):
        order = Order.objects.create(
            user=self.customer, shipping_name="Cust", phone="9999999999", address="x", city="Hyd",
            postal_code="500001", payment_method=method, payment_status=payment_status,
            subtotal=Decimal("200"), total=Decimal("200"),
            latitude=DEST[0] if pin else None, longitude=DEST[1] if pin else None,
        )
        item = OrderItem.objects.create(order=order, product=self.product, seller=self.seller, name="Phone",
                                        price=Decimal("100"), quantity=2, status=status)
        return order, item

    def login(self, user):
        self.client.force_authenticate(user)

    def ship(self, **kw):
        """Seller marks an order shipped; returns (order, item, shipment)."""
        order, item = self.make_order(**kw)
        self.login(self.seller)
        r = self.client.patch(f"/api/seller/orders/{item.id}/", {"status": "shipped"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        return order, item, Shipment.objects.get(order=order)


class GeoTests(APITestCase):
    def test_distance_and_eta(self):
        km = haversine_km(*PICKUP, *DEST)
        self.assertTrue(5 < km < 9)
        self.assertIsNone(estimate_eta(None, None, 1, 1))
        self.assertIsNotNone(estimate_eta(*PICKUP, *DEST))


class ShipmentCreationTests(Base):
    def test_marking_shipped_creates_shipment_with_snapshots(self):
        order, item, s = self.ship()
        self.assertEqual(s.status, ShipmentStatus.AWAITING_PARTNER)
        self.assertEqual(s.seller, self.seller)
        self.assertEqual(float(s.pickup_lat), PICKUP[0])
        self.assertEqual(float(s.dest_lat), DEST[0])
        self.assertEqual(len(s.delivery_otp), 6)
        self.assertEqual(list(s.items.all()), [item])

    def test_second_item_joins_unsent_shipment(self):
        order, item, s = self.ship()
        item2 = OrderItem.objects.create(order=order, product=self.product, seller=self.seller, name="Case",
                                         price=Decimal("10"), quantity=1, status="processing")
        self.client.patch(f"/api/seller/orders/{item2.id}/", {"status": "shipped"}, format="json")
        self.assertEqual(Shipment.objects.filter(order=order).count(), 1)
        self.assertEqual(s.items.count(), 2)

    def test_seller_cannot_skip_the_otp_flow(self):
        _, item, _ = self.ship()
        for status in ("out_for_delivery", "delivered"):
            r = self.client.patch(f"/api/seller/orders/{item.id}/", {"status": status}, format="json")
            self.assertEqual(r.status_code, 422, status)

    def test_legacy_shipped_item_without_shipment_can_still_progress(self):
        _, item = self.make_order(status="shipped")
        self.login(self.seller)
        r = self.client.patch(f"/api/seller/orders/{item.id}/", {"status": "out_for_delivery"}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_seller_listing_flags_shipment(self):
        self.ship()
        rows = self.client.get("/api/seller/orders/").data
        self.assertTrue(rows[0]["has_shipment"])


class AssignmentTests(Base):
    def test_seller_assigns_partner(self):
        _, _, s = self.ship()
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        s.refresh_from_db()
        self.assertEqual(s.status, ShipmentStatus.ASSIGNED)
        self.assertEqual(s.partner, self.partner)

    def test_sellers_can_no_longer_assign_riders_smartcart_does(self):
        _, _, s = self.ship()
        r = self.client.post(f"/api/seller/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.assertEqual(r.status_code, 404)
        r = self.client.post(f"/api/seller/shipments/{s.id}/courier/", {"courier_name": "Delhivery", "tracking_number": "DL123456"}, format="json")
        self.assertEqual(r.status_code, 404)
        s.refresh_from_db()
        self.assertEqual(s.status, ShipmentStatus.AWAITING_PARTNER)
    def test_off_duty_and_inactive_partners_rejected(self):
        _, _, s = self.ship()
        self.partner.is_available = False
        self.partner.save()
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.assertEqual(r.status_code, 422)
        self.rider2.is_active = False
        self.rider2.save()
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner2.id}, format="json")
        self.assertEqual(r.status_code, 422)

    def test_seller_list_shows_progress_but_never_the_rider_pool_or_costs(self):
        self.ship()
        data = self.client.get("/api/seller/shipments/").data
        self.assertNotIn("partners", data)
        row = data["results"][0]
        for hidden in ("eligible_partners", "cod", "courier_payment", "partner_fee", "seller_fee"):
            self.assertNotIn(hidden, row)
        self.assertEqual(row["pickup_details"]["name"], "Shop")

    def test_admin_list_offers_only_available_partners(self):
        self.ship()
        self.partner2.is_available = False
        self.partner2.save()
        self.login(self.admin)
        row = self.client.get("/api/admin/delivery/shipments/").data["results"][0]
        self.assertEqual([p["id"] for p in row["eligible_partners"]], [self.partner.id])
    def test_admin_can_reassign_before_departure_support_cannot(self):
        _, _, s = self.ship()
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner2.id}, format="json").status_code, 200)
        self.login(self.support)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/delivery/shipments/").status_code, 200)


@override_settings(DELIVERY_ALLOW_SIMULATION=True)
class FullDeliveryFlowTests(Base):
    def start(self, **kw):
        order, item, s = self.ship(**kw)
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.login(self.partner_user)
        r = self.client.post(f"/api/delivery/shipments/{s.id}/start/")
        self.assertEqual(r.status_code, 200, r.data)
        return order, item, s

    def test_happy_path_cod(self):
        order, item, s = self.start()
        item.refresh_from_db()
        self.assertEqual(item.status, "out_for_delivery")
        self.assertIsNotNone(item.out_for_delivery_at)

        r = self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": 17.45, "lng": 78.36}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["stored"])
        # an immediate second ping is ignored, not an error
        r = self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": 17.46, "lng": 78.37}, format="json")
        self.assertFalse(r.data["stored"])
        self.assertEqual(LocationPing.objects.filter(shipment=s).count(), 1)

        # customer sees the live position, partner and OTP
        self.login(self.customer)
        t = self.client.get(f"/api/orders/{order.id}/tracking/").data
        sh = t["shipments"][0]
        self.assertEqual(sh["status"], "out_for_delivery")
        self.assertEqual(sh["location"], {"lat": 17.45, "lng": 78.36})
        self.assertEqual(sh["partner"]["name"], "Ravi")
        self.assertEqual(sh["delivery_otp"], s.delivery_otp)
        self.assertEqual(len(sh["trail"]), 1)
        self.assertIsNotNone(sh["eta"])

        # wrong then right code
        self.login(self.partner_user)
        r = self.client.post(f"/api/delivery/shipments/{s.id}/deliver/", {"otp": "000000" if s.delivery_otp != "000000" else "111111"}, format="json")
        self.assertEqual(r.status_code, 422)
        s.refresh_from_db()
        self.assertEqual(s.otp_attempts, 1)  # counted even though the request failed
        r = self.client.post(f"/api/delivery/shipments/{s.id}/deliver/", {"otp": s.delivery_otp}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        item.refresh_from_db()
        order.refresh_from_db()
        s.refresh_from_db()
        self.assertEqual(item.status, "delivered")
        self.assertIsNotNone(item.delivered_at)
        self.assertEqual(s.status, ShipmentStatus.DELIVERED)
        self.assertEqual(order.payment_status, "cod_collected")

    def test_online_paid_order_stays_paid(self):
        order, item, s = self.start(method="razorpay", payment_status="paid")
        self.client.post(f"/api/delivery/shipments/{s.id}/deliver/", {"otp": s.delivery_otp}, format="json")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "paid")

    def test_otp_hidden_before_departure_and_from_strangers(self):
        order, _, s = self.ship()
        self.login(self.customer)
        self.assertIsNone(self.client.get(f"/api/orders/{order.id}/tracking/").data["shipments"][0]["delivery_otp"])
        self.login(self.other)
        self.assertEqual(self.client.get(f"/api/orders/{order.id}/tracking/").status_code, 404)

    def test_otp_locks_after_five_wrong_codes(self):
        _, _, s = self.start()
        wrong = "000000" if s.delivery_otp != "000000" else "111111"
        for _ in range(5):
            self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/deliver/", {"otp": wrong}, format="json").status_code, 422)
        r = self.client.post(f"/api/delivery/shipments/{s.id}/deliver/", {"otp": s.delivery_otp}, format="json")
        self.assertEqual(r.status_code, 422)  # even the right code is refused once locked
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/reset-otp/").status_code, 200)
        s.refresh_from_db()
        self.assertEqual(s.otp_attempts, 0)
        self.login(self.partner_user)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/deliver/", {"otp": s.delivery_otp}, format="json").status_code, 200)

    def test_partner_only_sees_and_drives_own_shipments(self):
        _, _, s = self.start()
        self.login(self.rider2)
        self.assertEqual(self.client.get(f"/api/delivery/shipments/{s.id}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": 1, "lng": 1}, format="json").status_code, 422)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/deliver/", {"otp": s.delivery_otp}, format="json").status_code, 422)
        self.assertEqual(self.client.get("/api/delivery/shipments/").data["active"], [])

    def test_ping_validation_and_state(self):
        order, _, s = self.ship()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.login(self.partner_user)
        # before start
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": 17, "lng": 78}, format="json").status_code, 422)
        self.client.post(f"/api/delivery/shipments/{s.id}/start/")
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": 95, "lng": 78}, format="json").status_code, 422)
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": "abc", "lng": 78}, format="json").status_code, 422)

    @override_settings(DELIVERY_ALLOW_SIMULATION=False)
    def test_simulation_can_be_disabled(self):
        _, _, s = self.start()
        r = self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": 17.4, "lng": 78.3, "simulated": True}, format="json")
        self.assertEqual(r.status_code, 422)
        self.assertFalse(self.client.get("/api/delivery/me/").data["simulation_allowed"])

    def test_simulated_ping_is_flagged_for_the_customer(self):
        order, _, s = self.start()
        self.client.post(f"/api/delivery/shipments/{s.id}/ping/", {"lat": 17.4, "lng": 78.3, "simulated": True}, format="json")
        self.login(self.customer)
        self.assertTrue(self.client.get(f"/api/orders/{order.id}/tracking/").data["shipments"][0]["is_demo"])

    def test_cod_cash_shown_to_partner(self):
        _, _, s = self.start()
        d = self.client.get(f"/api/delivery/shipments/{s.id}/").data
        self.assertEqual(d["payment"]["collect_cash"], "200.00")

    def test_cancelled_items_drop_out_of_shipment(self):
        order, item, s = self.ship()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        item.status = "cancelled"
        item.save()
        self.login(self.partner_user)
        self.assertEqual(self.client.get("/api/delivery/shipments/").data["active"], [])
        self.assertEqual(self.client.post(f"/api/delivery/shipments/{s.id}/start/").status_code, 422)

    def test_admin_live_map_lists_only_moving_shipments(self):
        _, _, s = self.start()
        self.login(self.admin)
        self.assertEqual([x["id"] for x in self.client.get("/api/admin/delivery/live/").data["results"]], [s.id])


class AdminPartnerTests(Base):
    def test_onboarding_and_permissions(self):
        body = {"name": "New Rider", "email": "new@x.com", "phone": "9000000000", "password": "Str0ng!Pass#99", "vehicle_type": "scooter"}
        self.login(self.support)
        self.assertEqual(self.client.post("/api/admin/delivery/partners/", body, format="json").status_code, 403)
        self.login(self.admin)
        r = self.client.post("/api/admin/delivery/partners/", body, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(User.objects.get(email="new@x.com").role, Role.DELIVERY)
        self.assertEqual(self.client.post("/api/admin/delivery/partners/", body, format="json").status_code, 422)
        self.assertEqual(len(self.client.get("/api/admin/delivery/partners/").data), 3)

    def test_cannot_deactivate_partner_on_the_road(self):
        _, _, s = self.ship()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        with override_settings(DELIVERY_ALLOW_SIMULATION=True):
            self.login(self.partner_user)
            self.client.post(f"/api/delivery/shipments/{s.id}/start/")
        self.login(self.admin)
        r = self.client.patch(f"/api/admin/delivery/partners/{self.partner.id}/", {"is_active": False}, format="json")
        self.assertEqual(r.status_code, 422)

    def test_roles_are_isolated(self):
        self.login(self.customer)
        self.assertEqual(self.client.get("/api/delivery/shipments/").status_code, 403)
        self.login(self.partner_user)
        self.assertEqual(self.client.get("/api/seller/shipments/").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/delivery/partners/").status_code, 403)

    def test_public_registration_cannot_pick_delivery_role(self):
        r = self.client.post("/api/auth/register/", {"name": "X", "email": "x@x.com", "password": "Str0ng!Pass#99",
                                                       "confirm_password": "Str0ng!Pass#99", "role": "delivery"}, format="json")
        self.assertEqual(r.status_code, 400)


class PinAtCheckoutTests(Base):
    def test_saved_address_stores_and_validates_pin(self):
        self.login(self.customer)
        base = {"label": "Home", "full_name": "C", "phone": "9999999999", "house_building": "1", "street": "s",
                "locality": "l", "city": "Hyd", "state": "TS", "postal_code": "500081"}
        r = self.client.post("/api/shipping-addresses/", {**base, "latitude": "17.440000", "longitude": "78.350000"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["latitude"], "17.440000")
        self.assertEqual(self.client.post("/api/shipping-addresses/", {**base, "latitude": "17.44"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/shipping-addresses/", {**base, "latitude": "99", "longitude": "78"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/shipping-addresses/", base, format="json").status_code, 201)

    def test_checkout_copies_pin_onto_order(self):
        from shop.models import CartItem

        self.login(self.customer)
        CartItem.objects.create(user=self.customer, product=self.product, quantity=1)
        body = {"shipping_name": "C", "phone": "9999999999", "address": "x", "city": "Hyd", "postal_code": "500081",
                "payment_method": "cod", "latitude": "17.440000", "longitude": "78.350000"}
        r = self.client.post("/api/orders/", body, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        order = Order.objects.get(pk=r.data["order"]["id"])
        self.assertEqual(float(order.latitude), 17.44)

    def test_seller_pickup_point(self):
        self.login(self.seller)
        r = self.client.patch("/api/seller/pickup/", {"pickup_lat": 17.5, "pickup_lng": 78.4, "pickup_address": "New shop"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.client.get("/api/seller/pickup/").data["pickup_lat"], 17.5)
        self.assertEqual(self.client.patch("/api/seller/pickup/", {"pickup_lat": 500, "pickup_lng": 1}, format="json").status_code, 422)
