"""SmartCart manages delivery centrally: sellers pack and hand over; the platform assigns riders or couriers,
pays for them, gets the cash-on-delivery money back, and never charges the customer for shipping."""
from decimal import Decimal
from unittest import mock

from adminpanel.models import PlatformSetting
from delivery import services
from delivery.models import DeliveryPartner, Shipment, ShipmentStatus
from delivery.tests import PASSWORD, PICKUP, Base
from delivery.tests_zones import ZoneBase
from shop.models import CustomerNotification, Order, OrderItem
from users.models import Role, SellerProfile, User

FORM = {"courier_name": "Delhivery", "tracking_number": "DL123456789", "courier_cost": "85.00"}
PROOF = "https://res.cloudinary.com/demo/image/upload/proof.jpg"


class CentralBase(Base):
    def ready(self, **kw):
        """The seller packs the parcel and marks it ready, with on-commit hooks running like they do in production."""
        order, item = self.make_order(**kw)
        self.login(self.seller)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.patch(f"/api/seller/orders/{item.id}/", {"status": "shipped"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        return order, item, Shipment.objects.get(order=order)

    def deliver_local(self, s):
        services.assign_partner(s.pk, self.partner.pk)
        Shipment.objects.filter(pk=s.pk).update(status="out_for_delivery")
        s.refresh_from_db()
        with mock.patch("delivery.services.secrets.compare_digest", return_value=True):
            services.complete_delivery(s.pk, self.partner_user, s.delivery_otp)
        s.refresh_from_db()
        return s


class ReadyForPickupTests(CentralBase):
    def test_marking_a_parcel_ready_stamps_it_and_tells_the_admins(self):
        _, _, s = self.ready()
        self.assertIsNotNone(s.ready_for_pickup_at)
        self.assertEqual(s.status, ShipmentStatus.AWAITING_PARTNER)
        note = CustomerNotification.objects.filter(user=self.admin, title="Parcel ready for pickup").first()
        self.assertIsNotNone(note)
        self.assertIn("Shop", note.message)

    def test_nothing_is_assigned_by_default(self):
        _, _, s = self.ready()
        self.assertIsNone(s.partner_id)

    def test_with_auto_assign_on_the_nearest_rider_gets_the_parcel(self):
        PlatformSetting.objects.update_or_create(pk=1, defaults={"auto_assign_partners": True})
        _, _, s = self.ready()
        self.assertEqual(s.status, ShipmentStatus.ASSIGNED)
        self.assertIsNotNone(s.partner_id)
        self.assertEqual(s.managed_by, "platform")

    def test_with_auto_assign_on_and_nobody_in_range_the_admins_are_told_to_book_a_courier(self):
        PlatformSetting.objects.update_or_create(pk=1, defaults={"auto_assign_partners": True})
        DeliveryPartner.objects.update(is_available=False)
        _, _, s = self.ready()
        self.assertEqual(s.status, ShipmentStatus.AWAITING_PARTNER)
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Book a courier").exists())

    def test_the_seller_cannot_run_the_last_mile_themselves(self):
        _, item, _ = self.ready()
        for status in ("out_for_delivery", "delivered"):
            self.assertEqual(self.client.patch(f"/api/seller/orders/{item.id}/", {"status": status}, format="json").status_code, 422)


class PickupAndDropTests(CentralBase):
    def test_a_rider_cannot_be_sent_when_the_pickup_location_is_unknown(self):
        SellerProfile.objects.filter(user=self.seller).update(pickup_lat=None, pickup_lng=None, pickup_address="")
        _, _, s = self.ready()
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/assign/", {"partner_id": self.partner.id}, format="json")
        self.assertEqual(r.status_code, 422)
        self.assertIn("pickup location", r.data["message"])

    def test_a_change_to_the_sellers_pickup_pin_is_picked_up_before_the_rider_is_assigned(self):
        _, _, s = self.ready()
        SellerProfile.objects.filter(user=self.seller).update(pickup_address="New shop, Kondapur", pickup_lat=Decimal("17.4600"), pickup_lng=Decimal("78.3600"))
        services.assign_partner(s.pk, self.partner.pk)
        s.refresh_from_db()
        self.assertEqual((s.pickup_address, float(s.pickup_lat)), ("New shop, Kondapur", 17.46))

    def test_the_rider_gets_clear_pickup_and_drop_details_and_the_cash_to_collect(self):
        _, _, s = self.ready()
        services.assign_partner(s.pk, self.partner.pk)
        self.login(self.partner_user)
        data = self.client.get(f"/api/delivery/shipments/{s.pk}/").data
        pickup, drop = data["pickup_details"], data["drop_details"]
        self.assertEqual((pickup["name"], pickup["address"]), ("Shop", "Shop, Madhapur"))
        self.assertEqual(pickup["point"], {"lat": PICKUP[0], "lng": PICKUP[1]})
        self.assertTrue(pickup["exact"])
        self.assertIn("google.com/maps", pickup["map_url"])
        self.assertIn("17.4948", drop["map_url"])
        self.assertEqual(drop["name"], "Cust")
        self.assertIn("500001", drop["address"])
        self.assertEqual(data["payment"]["collect_cash"], "200.00")

    def test_an_address_only_pickup_still_gives_the_rider_a_map_link(self):
        SellerProfile.objects.filter(user=self.seller).update(pickup_lat=None, pickup_lng=None)
        _, _, s = self.ready()
        services.assign_partner(s.pk, self.partner.pk, override=True)
        self.login(self.partner_user)
        pickup = self.client.get(f"/api/delivery/shipments/{s.pk}/").data["pickup_details"]
        self.assertIsNone(pickup["point"])
        self.assertIn("Shop%2C%20Madhapur", pickup["map_url"])


class FreeShippingTests(CentralBase):
    def test_customers_are_never_charged_for_shipping(self):
        PlatformSetting.objects.update_or_create(pk=1, defaults={"shipping_fee": Decimal("50.00"), "free_shipping_above": Decimal("999.00")})
        self.assertEqual(PlatformSetting.load().shipping_for(Decimal("100.00")), Decimal("0.00"))
        self.assertEqual(PlatformSetting.load().shipping_for(Decimal("5000.00")), Decimal("0.00"))
        data = self.client.get("/api/store-settings/").data
        self.assertEqual((data["shipping_fee"], data["free_shipping_above"]), ("0.00", "0.00"))
        self.assertNotIn("delivery_partner_fee", data)       # internal costs are not public
        self.assertNotIn("seller_logistics_fee", data)

    def test_the_admin_cannot_turn_shipping_charges_back_on(self):
        self.login(self.admin)
        r = self.client.put("/api/admin/settings/", {"shipping_fee": "75.00", "free_shipping_above": "500", "gst_percent": "0", "return_window_days": 7}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["shipping_fee"], r.data["free_shipping_above"]), ("0.00", "0.00"))
        self.assertEqual(PlatformSetting.load().shipping_fee, Decimal("0.00"))


class CashOnDeliveryTests(CentralBase):
    def test_a_parcel_collects_only_its_own_share_of_a_multi_seller_order(self):
        order, item = self.make_order()
        other = User.objects.create_user("s2@x.com", PASSWORD, name="S2", role=Role.SELLER)
        OrderItem.objects.create(order=order, product=self.product, seller=other, name="Case", price=Decimal("50"), quantity=1, status="processing")
        Order.objects.filter(pk=order.pk).update(subtotal=Decimal("250"), total=Decimal("250"))
        self.login(self.seller)
        self.client.patch(f"/api/seller/orders/{item.id}/", {"status": "shipped"}, format="json")
        s = Shipment.objects.get(order=order)
        self.assertEqual(services.cod_due(s), Decimal("200.00"))

    def test_prepaid_parcels_collect_nothing(self):
        _, _, s = self.ready(method="razorpay", payment_status="paid")
        self.assertEqual(services.cod_due(s), Decimal("0.00"))

    def test_cash_a_rider_collects_must_come_back_to_smartcart(self):
        _, _, s = self.ready()
        s = self.deliver_local(s)
        self.assertEqual(s.cod_amount, Decimal("200.00"))
        self.login(self.admin)
        row = next(p for p in self.client.get("/api/admin/delivery/partners/").data if p["id"] == self.partner.id)
        self.assertEqual(row["cash_held"], 200.0)
        pending = self.client.get("/api/admin/delivery/shipments/?cash=pending").data["results"]
        self.assertEqual([x["id"] for x in pending], [s.id])
        self.login(self.support)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/cod-received/", {}, format="json").status_code, 403)
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/cod-received/", {"reference": "Cash deposit 12"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIsNotNone(r.data["cod"]["remitted_at"])
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/cod-received/", {}, format="json").status_code, 422)
        row = next(p for p in self.client.get("/api/admin/delivery/partners/").data if p["id"] == self.partner.id)
        self.assertEqual(row["cash_held"], 0.0)

    def test_a_prepaid_delivery_has_no_cash_to_return(self):
        _, _, s = self.ready(method="razorpay", payment_status="paid")
        s = self.deliver_local(s)
        self.assertEqual(s.cod_amount, 0)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/cod-received/", {}, format="json").status_code, 422)


class AdminCourierFlowTests(ZoneBase):
    def test_smartcart_books_the_courier_and_the_cash_and_cost_are_tracked(self):
        s = self.far_shipment()
        self.login(self.admin)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", FORM, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["status"], r.data["managed_by"]), ("in_transit", "courier"))
        self.assertEqual(r.data["courier_payment"]["cost"], 85.0)
        self.assertEqual(r.data["cod"]["amount"], 200.0)                 # the courier will collect this cash
        self.assertEqual(r.data["cod"]["held_by"], "courier")
        # delivery proof, then the customer confirms
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-claim/", {"proof_url": "http://insecure/p.jpg"}, format="json").status_code, 422)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-claim/", {"proof_url": PROOF, "note": "Signed by Mr Rao"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["status"], "in_transit")
        self.login(self.customer)
        self.assertEqual(self.client.post(f"/api/orders/shipments/{s.id}/confirm-courier/", {}, format="json").status_code, 200)
        s.refresh_from_db()
        self.assertEqual((s.status, s.cod_amount, s.partner_fee), ("delivered", Decimal("200.00"), 0))
        # SmartCart pays the courier and gets the cash back
        self.login(self.admin)
        unpaid = self.client.get("/api/admin/delivery/shipments/?courier=unpaid").data["results"]
        self.assertEqual([x["id"] for x in unpaid], [s.id])
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-payment/", {"reference": "UTR1"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-payment/", {}, format="json").status_code, 422)
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/cod-received/", {"reference": "Courier remittance"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.client.get("/api/admin/delivery/shipments/?courier=unpaid").data["results"], [])

    def test_the_courier_charge_can_be_corrected_when_it_is_paid(self):
        s = self.far_shipment()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier/", {**FORM, "courier_cost": ""}, format="json")
        self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-payment/", {}, format="json").status_code, 422)   # no charge entered yet
        r = self.client.post(f"/api/admin/delivery/shipments/{s.id}/courier-payment/", {"amount": "92.50", "reference": "Invoice 77"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["courier_payment"]["cost"], 92.5)

    def test_sellers_cannot_book_couriers_or_claim_deliveries(self):
        s = self.far_shipment()
        self.login(self.seller)
        for path in ("courier", "courier-claim", "courier-payment", "cod-received"):
            self.assertEqual(self.client.post(f"/api/admin/delivery/shipments/{s.id}/{path}/", FORM, format="json").status_code, 403, path)

    def test_proof_uploads_are_admin_only_and_need_an_image(self):
        self.login(self.admin)
        self.assertEqual(self.client.post("/api/admin/delivery/upload-proof/", {}, format="multipart").status_code, 422)
        self.login(self.seller)
        self.assertEqual(self.client.post("/api/admin/delivery/upload-proof/", {}, format="multipart").status_code, 403)


class EconomicsTests(ZoneBase):
    def test_commission_and_fees_are_set_against_rider_and_courier_costs(self):
        PlatformSetting.objects.update_or_create(pk=1, defaults={"seller_logistics_fee": Decimal("15.00")})
        # one local parcel delivered by a SmartCart rider ...
        _, _, local = self.ship()
        services.assign_partner(local.pk, self.partner.pk)
        Shipment.objects.filter(pk=local.pk).update(status="out_for_delivery")
        local.refresh_from_db()
        with mock.patch("delivery.services.secrets.compare_digest", return_value=True):
            services.complete_delivery(local.pk, self.partner_user, local.delivery_otp)
        # ... and one far parcel sent by courier
        far = self.far_shipment()
        self.login(self.admin)
        self.client.post(f"/api/admin/delivery/shipments/{far.id}/courier/", FORM, format="json")
        self.client.post(f"/api/admin/delivery/shipments/{far.id}/courier-claim/", {"proof_url": PROOF}, format="json")
        self.login(self.customer)
        self.client.post(f"/api/orders/shipments/{far.id}/confirm-courier/", {}, format="json")

        self.login(self.admin)
        d = self.client.get("/api/admin/delivery/economics/?days=30").data
        self.assertEqual((d["parcels"], d["local_parcels"], d["courier_parcels"]), (2, 1, 1))
        self.assertEqual(d["sales"], 400.0)
        self.assertEqual(d["commission"], 40.0)                  # 10% default rate on 400
        self.assertEqual(d["seller_delivery_fees"], 30.0)        # 15 per delivered parcel
        self.assertEqual(d["revenue"], 70.0)
        self.assertEqual((d["rider_fees"], d["courier_costs"], d["delivery_costs"]), (40.0, 85.0, 125.0))
        self.assertEqual(d["net"], -55.0)
        self.assertEqual(d["per_parcel"]["cost"], 62.5)
        self.assertEqual(d["to_pay"], {"riders": 40.0, "couriers": 85.0})
        self.assertEqual(d["cash_to_receive"]["total"], 400.0)
        self.login(self.support)
        self.assertEqual(self.client.get("/api/admin/delivery/economics/").status_code, 200)
        self.login(self.seller)
        self.assertEqual(self.client.get("/api/admin/delivery/economics/").status_code, 403)

    def test_the_seller_delivery_fee_comes_out_of_the_sellers_earnings(self):
        PlatformSetting.objects.update_or_create(pk=1, defaults={"seller_logistics_fee": Decimal("15.00")})
        _, _, s = self.ship()
        services.assign_partner(s.pk, self.partner.pk)
        Shipment.objects.filter(pk=s.pk).update(status="out_for_delivery")
        s.refresh_from_db()
        with mock.patch("delivery.services.secrets.compare_digest", return_value=True):
            services.complete_delivery(s.pk, self.partner_user, s.delivery_otp)
        self.login(self.seller)
        a = self.client.get("/api/seller/earnings/").data["account"]
        self.assertEqual((a["gross"], a["commission"], a["delivery_fees"], a["net"]), ("200.00", "20.00", "15.00", "165.00"))
