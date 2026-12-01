from rest_framework.test import APITestCase

from adminpanel.models import AdminAccess, AdminLevel
from catalog.models import Product
from delivery.models import ServiceablePincode
from users.models import Role, User

from .models import Order, OrderItem, Review

SHIP = {"shipping_name": "Alex", "phone": "+91 98765 43210", "address": "1 Main St", "city": "Hyderabad", "postal_code": "500001"}


class ReviewTests(APITestCase):
    def setUp(self):
        self.seller = User.objects.create_user("s@x.com", "Pass!word123", name="Seller", role=Role.SELLER)
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Priya Sharma", role=Role.CUSTOMER)
        self.other = User.objects.create_user("o@x.com", "Pass!word123", name="Other", role=Role.CUSTOMER)
        self.admin = User.objects.create_user("a@x.com", "Pass!word123", name="Admin", role=Role.ADMIN)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="10.00", stock=5)
        self.url = f"/api/products/{self.p.id}/reviews/mine/"

    def _purchase(self, user, status):
        order = Order.objects.create(user=user, shipping_name="A", phone="1", address="x", city="c", postal_code="500001", total="10.00")
        return OrderItem.objects.create(order=order, product=self.p, seller=self.seller, name="Lamp", price="10.00", quantity=1, status=status)

    def test_only_delivered_purchases_can_review(self):
        self.client.force_authenticate(self.cust)
        self.assertFalse(self.client.get(self.url).data["can_review"])
        self.assertEqual(self.client.put(self.url, {"rating": 5}, format="json").status_code, 422)
        self._purchase(self.cust, "shipped")
        self.assertEqual(self.client.put(self.url, {"rating": 5}, format="json").status_code, 422)
        self._purchase(self.cust, "delivered")
        self.assertTrue(self.client.get(self.url).data["can_review"])
        r = self.client.put(self.url, {"rating": 4, "title": "Nice", "body": "Works well"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(r.data["review"]["verified"])
        self.assertEqual(r.data["review"]["reviewer"], "Priya S.")

    def test_rating_validation_and_one_review_per_product(self):
        self._purchase(self.cust, "delivered")
        self.client.force_authenticate(self.cust)
        for bad in (0, 6, "5", None, True):
            self.assertEqual(self.client.put(self.url, {"rating": bad}, format="json").status_code, 422, bad)
        self.assertEqual(self.client.put(self.url, {"rating": 5}, format="json").status_code, 201)
        self.assertEqual(self.client.put(self.url, {"rating": 3}, format="json").status_code, 200)  # edit, not a second review
        self.assertEqual(Review.objects.filter(product=self.p).count(), 1)
        self.p.refresh_from_db()
        self.assertEqual((float(self.p.rating_avg), self.p.rating_count), (3.0, 1))

    def test_summary_sort_and_filter(self):
        for user, stars in ((self.cust, 5), (self.other, 2)):
            self._purchase(user, "delivered")
            self.client.force_authenticate(user)
            self.client.put(self.url, {"rating": stars}, format="json")
        self.client.force_authenticate(None)
        r = self.client.get(f"/api/products/{self.p.id}/reviews/")
        self.assertEqual(r.data["summary"]["count"], 2)
        self.assertEqual(r.data["summary"]["average"], 3.5)
        self.assertEqual([x["rating"] for x in self.client.get(f"/api/products/{self.p.id}/reviews/", {"sort": "high"}).data["results"]], [5, 2])
        self.assertEqual(self.client.get(f"/api/products/{self.p.id}/reviews/", {"rating": 2}).data["count"], 1)
        flat = Product.objects.create(seller=self.seller, name="Flat", price="5.00", stock=1)
        names = [x["name"] for x in self.client.get("/api/products/", {"sort": "rating"}).data["results"]]
        self.assertEqual(names[0], "Lamp")
        self.assertEqual(self.client.get("/api/products/", {"min_rating": 4}).data["count"], 0)
        flat.delete()

    def test_admin_hide_removes_review_from_rating(self):
        self._purchase(self.cust, "delivered")
        self.client.force_authenticate(self.cust)
        rid = self.client.put(self.url, {"rating": 1, "body": "rude words"}, format="json").data["review"]["id"]
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(f"/api/admin/reviews/{rid}/moderate/", {"hidden": True}, format="json").status_code, 422)  # reason needed
        r = self.client.post(f"/api/admin/reviews/{rid}/moderate/", {"hidden": True, "reason": "Abusive"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.p.refresh_from_db()
        self.assertEqual(self.p.rating_count, 0)
        self.assertEqual(self.client.get(f"/api/products/{self.p.id}/reviews/").data["count"], 0)
        # support staff can look but not moderate
        AdminAccess.objects.create(user=self.admin, level=AdminLevel.SUPPORT)
        self.assertEqual(self.client.get("/api/admin/reviews/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/admin/reviews/{rid}/moderate/", {"hidden": False}, format="json").status_code, 403)


class GalleryTests(APITestCase):
    def test_seller_gallery_round_trip(self):
        seller = User.objects.create_user("s@x.com", "Pass!word123", name="Seller", role=Role.SELLER)
        self.client.force_authenticate(seller)
        urls = ["https://img.test/a.jpg", "https://img.test/b.jpg", "https://img.test/c.jpg"]
        r = self.client.post("/api/seller/products/", {"name": "Chair", "price": "9.00", "stock": 3, "gallery_urls": urls}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["image_url"], urls[0])
        self.assertEqual(r.data["images"], urls)
        r = self.client.patch(f"/api/seller/products/{r.data['id']}/", {"gallery_urls": [urls[2], urls[1]]}, format="json")
        self.assertEqual(r.data["images"], [urls[2], urls[1]])
        too_many = [f"https://img.test/{i}.jpg" for i in range(7)]
        self.assertEqual(self.client.post("/api/seller/products/", {"name": "X", "price": "1", "stock": 1, "gallery_urls": too_many}, format="json").status_code, 400)


class PincodeTests(APITestCase):
    def setUp(self):
        self.seller = User.objects.create_user("s@x.com", "Pass!word123", name="Seller", role=Role.SELLER)
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Cust", role=Role.CUSTOMER)
        self.admin = User.objects.create_user("a@x.com", "Pass!word123", name="Admin", role=Role.ADMIN)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="10.00", stock=5)

    def test_everywhere_serviceable_until_areas_are_configured(self):
        r = self.client.get("/api/pincode/check/", {"pin": "500001"})
        self.assertTrue(r.data["serviceable"])
        self.assertFalse(self.client.get("/api/pincode/check/", {"pin": "12345"}).data["valid"])

    def test_configured_areas_limit_delivery_and_checkout(self):
        ServiceablePincode.objects.create(pincode="500001", city="Hyderabad", min_days=1, max_days=2, cod_available=False)
        r = self.client.get("/api/pincode/check/", {"pin": "500001"}).data
        self.assertTrue(r["serviceable"])
        self.assertFalse(r["cod_available"])
        self.assertEqual((r["min_days"], r["max_days"]), (2, 3))  # +1 day for the seller to pack
        self.assertFalse(self.client.get("/api/pincode/check/", {"pin": "110001"}).data["serviceable"])
        self.client.force_authenticate(self.cust)
        self.client.post("/api/cart/items/", {"product_id": self.p.id, "quantity": 1}, format="json")
        self.assertEqual(self.client.post("/api/orders/", {**SHIP, "postal_code": "110001", "payment_method": "razorpay"}, format="json").status_code, 422)
        self.assertEqual(self.client.post("/api/orders/", {**SHIP, "payment_method": "cod"}, format="json").status_code, 422)  # no COD there
        self.assertEqual(self.client.post("/api/orders/", {**SHIP, "payment_method": "razorpay"}, format="json").status_code, 201)

    def test_admin_bulk_add(self):
        self.client.force_authenticate(self.admin)
        r = self.client.post("/api/admin/service-areas/add/", {"pincodes": "500001, 500002\n500003", "city": "Hyderabad", "min_days": 1, "max_days": 3}, format="json")
        self.assertEqual(r.data, {"added": 3, "skipped": 0})
        self.assertEqual(self.client.post("/api/admin/service-areas/add/", {"pincodes": "500001 60000"}, format="json").status_code, 422)
        self.assertEqual(self.client.get("/api/admin/service-areas/", {"q": "5000"}).data["count"], 3)
