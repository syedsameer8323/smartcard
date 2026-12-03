"""Delete my account: customers, sellers and delivery partners."""
from decimal import Decimal

from rest_framework.test import APITestCase

from adminpanel.models import SellerPayout
from adminpanel.tests_phase2 import PASSWORD, make_order
from catalog.models import Category, Product
from delivery.models import DeliveryPartner, Shipment
from shop.models import CartItem, CustomerNotification, Order, Review
from shop.reviews import recompute_product_rating
from users.models import DELETED_USER_EMAIL, DeletedAccount, Role, SellerProfile, SellerStatus, User

URL = "/api/auth/me/delete/"
OK = {"confirm": "DELETE", "password": PASSWORD, "reason": "privacy", "feedback": "Just tidying up"}


class Base(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin@x.com", PASSWORD, name="Admin", role=Role.ADMIN)
        self.cust = User.objects.create_user("riya.sharma@gmail.com", PASSWORD, name="Riya Sharma", role=Role.CUSTOMER)
        self.seller = User.objects.create_user("sell@x.com", PASSWORD, name="Seller", role=Role.SELLER)
        SellerProfile.objects.create(user=self.seller, store_name="Shop", status=SellerStatus.APPROVED)
        self.cat = Category.objects.create(name="Gadgets", slug="gadgets")
        self.product = Product.objects.create(seller=self.seller, category=self.cat, name="Phone", price=Decimal("100.00"), stock=10)

    def delete(self, user, data=None):
        self.client.force_authenticate(user)
        return self.client.post(URL, data or OK, format="json")


class CustomerDeletionTests(Base):
    def test_customer_is_removed_and_orders_are_anonymised(self):
        order, item = make_order(self.cust, self.seller, self.product, qty=2, status="delivered")
        Order.objects.filter(pk=order.pk).update(shipping_name="Riya Sharma", phone="9999999999", address="12 Rose Street", email=self.cust.email,
                                                 house_building="12", street="Rose Street", latitude=Decimal("17.385"), longitude=Decimal("78.486"))
        Review.objects.create(product=self.product, user=self.cust, order_item=item, rating=5, title="Great")
        recompute_product_rating(self.product.pk)
        CartItem.objects.create(user=self.cust, product=self.product, quantity=1)
        CustomerNotification.objects.create(user=self.cust, kind="info", title="Hi")
        pk = self.cust.pk

        r = self.delete(self.cust)
        self.assertEqual(r.status_code, 200, r.data)

        self.assertFalse(User.objects.filter(pk=pk).exists())                       # really gone
        self.assertFalse(CartItem.objects.filter(user_id=pk).exists())
        self.assertFalse(CustomerNotification.objects.filter(user_id=pk).exists())
        self.assertFalse(Review.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.rating_count, 0)                              # rating refreshed
        order.refresh_from_db()                                                     # order kept for the seller
        self.assertEqual(order.user.email, DELETED_USER_EMAIL)
        self.assertFalse(order.user.is_active)
        self.assertEqual((order.shipping_name, order.phone, order.address, order.email, order.street), ("Deleted customer", "", "", "", ""))
        self.assertIsNone(order.latitude)
        self.assertEqual(order.items.get().quantity, 2)
        record = DeletedAccount.objects.get()
        self.assertEqual((record.role, record.email_masked, record.reason, record.orders_kept), ("customer", "r***@gmail.com", "privacy", 1))
        self.assertTrue(CustomerNotification.objects.filter(user=self.admin, title="Account deleted").exists())

    def test_wrong_password_or_missing_confirmation_deletes_nothing(self):
        self.assertEqual(self.delete(self.cust, {**OK, "password": "nope"}).status_code, 400)
        self.assertEqual(self.delete(self.cust, {**OK, "confirm": "delete"}).status_code, 400)
        self.assertEqual(self.delete(self.cust, {"password": PASSWORD}).status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.cust.pk).exists())
        self.assertEqual(DeletedAccount.objects.count(), 0)

    def test_orders_still_on_the_way_block_deletion(self):
        make_order(self.cust, self.seller, self.product, status="shipped")
        self.client.force_authenticate(self.cust)
        preview = self.client.get(URL).data
        self.assertFalse(preview["can_delete"])
        self.assertIn("still on the way", preview["blockers"][0])
        r = self.delete(self.cust)
        self.assertEqual(r.status_code, 409)
        self.assertTrue(User.objects.filter(pk=self.cust.pk).exists())

    def test_google_account_without_a_password_only_needs_the_confirmation(self):
        g = User.objects.create_user("g@x.com", None, name="G", role=Role.CUSTOMER)
        g.set_unusable_password()
        g.save()
        self.client.force_authenticate(g)
        self.assertFalse(self.client.get(URL).data["needs_password"])
        self.assertEqual(self.client.post(URL, {"confirm": "DELETE"}, format="json").status_code, 200)
        self.assertFalse(User.objects.filter(pk=g.pk).exists())

    def test_needs_login_and_admins_cannot_use_it(self):
        self.assertEqual(self.client.post(URL, OK, format="json").status_code, 401)
        r = self.delete(self.admin)
        self.assertEqual(r.status_code, 409)
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())


class SellerDeletionTests(Base):
    def test_seller_listings_are_removed_and_payouts_keep_without_identity(self):
        _, item = make_order(self.cust, self.seller, self.product, qty=2, status="delivered")  # 200 gross, 10% commission -> 180 owed
        self.client.force_authenticate(self.seller)
        self.assertIn("owes you", " ".join(self.client.get(URL).data["blockers"]))
        self.assertEqual(self.delete(self.seller).status_code, 409)

        SellerPayout.objects.create(seller=self.seller, amount=Decimal("180.00"), reference="UTR123")
        r = self.delete(self.seller)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(User.objects.filter(pk=self.seller.pk).exists())
        self.assertFalse(SellerProfile.objects.exists())
        self.assertFalse(Product.objects.exists())                                   # listings removed
        item.refresh_from_db()
        self.assertIsNone(item.seller)                                               # order history stays, seller link gone
        payout = SellerPayout.objects.get()
        self.assertEqual((payout.seller.email, payout.amount), (DELETED_USER_EMAIL, Decimal("180.00")))
        record = DeletedAccount.objects.get()
        self.assertEqual((record.role, record.products_removed), ("seller", 1))

    def test_open_orders_block_a_seller(self):
        make_order(self.cust, self.seller, self.product, status="processing")
        r = self.delete(self.seller)
        self.assertEqual(r.status_code, 409)
        self.assertIn("to fulfil", r.data["blockers"][0])

    def test_seller_with_nothing_pending_can_leave(self):
        self.assertEqual(self.delete(self.seller).status_code, 200)
        self.assertFalse(Product.objects.exists())


class DeliveryDeletionTests(Base):
    def setUp(self):
        super().setUp()
        self.rider = User.objects.create_user("rider@x.com", PASSWORD, name="Rider", role=Role.DELIVERY)
        self.partner = DeliveryPartner.objects.create(user=self.rider, phone="9000000000")

    def shipment(self, status):
        order, _ = make_order(self.cust, self.seller, self.product, status="shipped")
        return Shipment.objects.create(order=order, seller=self.seller, partner=self.partner, status=status, delivery_otp="123456")

    def test_a_delivery_in_progress_blocks_deletion(self):
        self.shipment("out_for_delivery")
        r = self.delete(self.rider)
        self.assertEqual(r.status_code, 409)
        self.assertTrue(User.objects.filter(pk=self.rider.pk).exists())

    def test_finished_deliveries_are_kept_without_the_partner(self):
        s = self.shipment("delivered")
        self.assertEqual(self.delete(self.rider).status_code, 200)
        self.assertFalse(User.objects.filter(pk=self.rider.pk).exists())
        self.assertFalse(DeliveryPartner.objects.exists())
        s.refresh_from_db()
        self.assertIsNone(s.partner)


class AdminSideTests(Base):
    def test_dashboard_lists_deletions_and_hides_the_placeholder(self):
        make_order(self.cust, self.seller, self.product, status="delivered")
        self.assertEqual(self.delete(self.cust).status_code, 200)
        self.client.force_authenticate(self.admin)
        d = self.client.get("/api/admin/dashboard/").data
        self.assertEqual(d["deleted_accounts"]["total"], 1)
        self.assertEqual(d["deleted_accounts"]["last_30_days"], 1)
        self.assertEqual(d["deleted_accounts"]["by_role"], {"customer": 1, "seller": 0, "delivery": 0})
        self.assertEqual(d["deleted_accounts"]["recent"][0]["email"], "r***@gmail.com")
        self.assertNotIn("riya", str(d["deleted_accounts"]).lower().replace("r***", ""))
        self.assertEqual(d["users"]["customers"], 0)                                # the placeholder is not counted
        self.assertEqual(d["users"]["blocked"], 0)
        users = self.client.get("/api/admin/users/").data["results"]
        self.assertNotIn(DELETED_USER_EMAIL, [u["email"] for u in users])
