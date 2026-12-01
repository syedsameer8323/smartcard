import io
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APITestCase

from adminpanel.models import SellerPayout
from catalog.models import Category, Product
from users.models import Role, SellerProfile, User

from .models import Order, OrderItem, ReturnRequest

NOW = timezone.now


def make_seller(email="s@x.com", rate="10.00"):
    user = User.objects.create_user(email, "Pass!word123", name="Seller", role=Role.SELLER)
    SellerProfile.objects.update_or_create(user=user, defaults={"store_name": "Raj Stores", "commission_rate": Decimal(rate), "status": "approved",
                                                                  "pickup_address": "12 Market Rd"})
    return user


def make_order(customer, seller, product, qty=1, price="100.00", status="delivered", days_ago=1, method="cod", **extra):
    order = Order.objects.create(user=customer, shipping_name="Alex", phone="9999999999", address="1 Main", city="Hyderabad", postal_code="500001",
                                 subtotal=Decimal(price) * qty, total=Decimal(price) * qty, payment_method=method,
                                 payment_status="cod_collected" if status == "delivered" else "cod_pending", **extra)
    item = OrderItem.objects.create(order=order, product=product, seller=seller, name=product.name, price=price, quantity=qty, status=status,
                                    delivered_at=NOW() - timedelta(days=days_ago) if status == "delivered" else None)
    return order, item


class SellerEarningsTests(APITestCase):
    def setUp(self):
        self.seller = make_seller()
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Cust", role=Role.CUSTOMER)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="100.00", stock=9)

    def test_earnings_commission_returns_and_payouts(self):
        _, a = make_order(self.cust, self.seller, self.p, qty=2, price="100.00")  # 200 sold
        make_order(self.cust, self.seller, self.p, qty=1, price="100.00")         # 100 sold
        make_order(self.cust, self.seller, self.p, qty=1, price="50.00", status="shipped")  # not delivered yet
        ReturnRequest.objects.create(order_item=a, user=self.cust, kind="refund", reason="damaged", status="completed", refund_amount="50.00")
        SellerPayout.objects.create(seller=self.seller, amount="100.00")
        self.client.force_authenticate(self.seller)
        d = self.client.get("/api/seller/earnings/").data
        acc = d["account"]
        # sales 300, returns 50, commission 10% of 250 = 25, net 225, paid 100, balance 125, in progress 50
        self.assertEqual((acc["gross"], acc["returns"], acc["commission"], acc["net"]), ("300.00", "50.00", "25.00", "225.00"))
        self.assertEqual((acc["paid_out"], acc["balance"], acc["in_progress"]), ("100.00", "125.00", "50.00"))
        self.assertEqual(d["period"]["orders"], 2)
        self.assertEqual(d["recent_payouts"][0]["amount"], "100.00")

    def test_item_rows_pagination_range_and_export(self):
        make_order(self.cust, self.seller, self.p, days_ago=40)
        _, recent = make_order(self.cust, self.seller, self.p, days_ago=2)
        self.client.force_authenticate(self.seller)
        self.assertEqual(self.client.get("/api/seller/earnings/items/").data["count"], 2)
        start = (timezone.localdate() - timedelta(days=5)).isoformat()
        r = self.client.get("/api/seller/earnings/items/", {"date_from": start}).data
        self.assertEqual(r["count"], 1)
        self.assertEqual((r["results"][0]["commission"], r["results"][0]["net"]), ("10.00", "90.00"))
        self.assertEqual(r["commission_rate"], "10.00")
        csv = self.client.get("/api/seller/earnings/export/")
        self.assertEqual(csv.status_code, 200)
        self.assertIn("text/csv", csv["Content-Type"])
        self.assertEqual(csv.content.decode("utf-8-sig").count("\n"), 3)  # header + 2 rows

    def test_sellers_only_see_their_own_money_and_customers_are_blocked(self):
        other = make_seller("o@x.com")
        op = Product.objects.create(seller=other, name="Other", price="10.00", stock=1)
        make_order(self.cust, other, op, price="10.00")
        SellerPayout.objects.create(seller=other, amount="5.00")
        self.client.force_authenticate(self.seller)
        self.assertEqual(self.client.get("/api/seller/earnings/").data["account"]["gross"], "0.00")
        self.assertEqual(self.client.get("/api/seller/payouts/").data["count"], 0)
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.get("/api/seller/earnings/").status_code, 403)

    def test_admin_ledger_also_subtracts_returns(self):
        _, a = make_order(self.cust, self.seller, self.p, qty=1, price="100.00")
        ReturnRequest.objects.create(order_item=a, user=self.cust, kind="refund", reason="damaged", status="completed", refund_amount="100.00")
        admin = User.objects.create_user("a@x.com", "Pass!word123", name="Admin", role=Role.ADMIN)
        self.client.force_authenticate(admin)
        row = self.client.get("/api/admin/finance/").data["results"][0]
        self.assertEqual((row["gross"], row["returns"], row["commission"], row["net"]), ("100.00", "100.00", "0.00", "0.00"))


class DocumentTests(APITestCase):
    def setUp(self):
        self.seller = make_seller()
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Cust", role=Role.CUSTOMER)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="100.00", stock=9)
        self.order, _ = make_order(self.cust, self.seller, self.p, qty=2, status="confirmed")

    def test_slip_and_label_pdfs(self):
        self.client.force_authenticate(self.seller)
        for name in ("packing-slips", "labels"):
            r = self.client.get(f"/api/seller/documents/{name}/", {"orders": str(self.order.id)})
            self.assertEqual(r.status_code, 200, r.content[:200])
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertTrue(r.content.startswith(b"%PDF"))

    def test_other_sellers_orders_and_bad_input_are_refused(self):
        other = make_seller("o@x.com")
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get("/api/seller/documents/labels/", {"orders": str(self.order.id)}).status_code, 422)
        self.client.force_authenticate(self.seller)
        self.assertEqual(self.client.get("/api/seller/documents/labels/", {"orders": "abc"}).status_code, 422)
        self.assertEqual(self.client.get("/api/seller/documents/labels/").status_code, 422)
        self.client.force_authenticate(self.cust)
        self.assertEqual(self.client.get("/api/seller/documents/labels/", {"orders": str(self.order.id)}).status_code, 403)

    def test_cod_amount_on_label_logic(self):
        from .shipping_docs import cod_amount
        self.assertEqual(cod_amount(Order.objects.prefetch_related("items").get(pk=self.order.pk), self.seller), Decimal("200.00"))
        Order.objects.filter(pk=self.order.pk).update(payment_method="razorpay")
        self.assertIsNone(cod_amount(Order.objects.prefetch_related("items").get(pk=self.order.pk), self.seller))


def csv_file(text, name="products.csv"):
    return SimpleUploadedFile(name, text.encode("utf-8"), content_type="text/csv")


class BulkImportTests(APITestCase):
    URL = "/api/seller/products/import/"

    def setUp(self):
        self.seller = make_seller()
        self.cat = Category.objects.create(name="Fashion", slug="fashion")
        self.client.force_authenticate(self.seller)

    def post(self, text, mode="preview"):
        return self.client.post(self.URL, {"file": csv_file(text), "mode": mode}, format="multipart")

    def test_preview_saves_nothing_apply_creates(self):
        text = ("name,price,stock,category,images,options,active\n"
                "Tee,499,,Fashion,https://x.test/a.jpg|https://x.test/b.jpg,S:5|M:3,yes\n"
                "Bottle,349.50,40,,,,no\n")
        r = self.post(text)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["summary"]["create"], r.data["summary"]["errors"], r.data["summary"]["saved"]), (2, 0, 0))
        self.assertEqual(Product.objects.filter(seller=self.seller).count(), 0)
        r = self.post(text, "apply")
        self.assertEqual(r.data["summary"]["saved"], 2)
        tee = Product.objects.get(name="Tee")
        self.assertEqual((tee.stock, tee.category_id, tee.images.count(), tee.variants.count()), (8, self.cat.id, 1, 2))
        self.assertFalse(Product.objects.get(name="Bottle").is_active)

    def test_update_by_name_keeps_blank_cells_and_option_ids(self):
        r = self.post("name,price,options\nTee,499,S:5|M:3\n", "apply")
        tee = Product.objects.get(pk=r.data["rows"][0]["id"])
        size_s = tee.variants.get(label="S").id
        r = self.post("name,price,stock,options\ntee,,,S:9|L:1\n", "apply")  # same name, different case; price blank -> unchanged
        self.assertEqual(r.data["summary"]["update"], 1)
        tee.refresh_from_db()
        self.assertEqual((str(tee.price), tee.stock), ("499.00", 10))
        self.assertEqual(tee.variants.get(label="S").id, size_s)  # same option row, so carts keep working
        self.assertEqual(sorted(tee.variants.values_list("label", flat=True)), ["L", "S"])
        self.assertEqual(Product.objects.filter(seller=self.seller).count(), 1)

    def test_bad_rows_are_reported_and_good_rows_still_save(self):
        text = ("name,price,stock,category,options,active\n"
                "Good,10,1,,,yes\n"
                ",10,1,,,yes\n"
                "NoPrice,,1,,,yes\n"
                "BadCat,10,1,Nope,,yes\n"
                "BadOpt,10,1,,S-5,yes\n"
                "BadActive,10,1,,,maybe\n"
                "Good,12,1,,,yes\n")
        r = self.post(text, "apply")
        s = r.data["summary"]
        self.assertEqual((s["saved"], s["errors"]), (1, 6))
        self.assertEqual(Product.objects.filter(seller=self.seller).count(), 1)
        self.assertEqual([x["line"] for x in r.data["rows"] if x["action"] == "error"], [3, 4, 5, 6, 7, 8])

    def test_cannot_touch_other_sellers_products_and_input_limits(self):
        other = make_seller("o@x.com")
        theirs = Product.objects.create(seller=other, name="Theirs", price="5.00", stock=1)
        r = self.post(f"id,name,price\n{theirs.id},Hacked,1\n", "apply")
        self.assertEqual(r.data["summary"]["errors"], 1)
        theirs.refresh_from_db()
        self.assertEqual(theirs.name, "Theirs")
        self.assertEqual(self.post("sku,title\n1,2\n").status_code, 422)          # no price column
        self.assertEqual(self.post("name,price\n").status_code, 422)              # no rows
        big = "name,price\n" + "\n".join(f"P{i},1" for i in range(501))
        self.assertEqual(self.post(big).status_code, 422)
        self.assertEqual(self.client.post(self.URL, {"mode": "preview"}, format="multipart").status_code, 422)  # no file

    def test_semicolon_files_and_template(self):
        r = self.post("name;price;stock\nSemi;12,5;3\n".replace("12,5", "12.5"), "apply")
        self.assertEqual(r.data["summary"]["saved"], 1)
        t = self.client.get(self.URL + "template/")
        self.assertEqual(t.status_code, 200)
        self.assertTrue(t.content.decode("utf-8-sig").startswith("id,name,price"))
        self.client.force_authenticate(User.objects.create_user("c@x.com", "Pass!word123", name="C", role=Role.CUSTOMER))
        self.assertEqual(self.client.get(self.URL + "template/").status_code, 403)


class AnalyticsRangeTests(APITestCase):
    def setUp(self):
        self.seller = make_seller()
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Cust", role=Role.CUSTOMER)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="100.00", stock=9)
        for days_ago, price in ((2, "100.00"), (45, "200.00"), (100, "300.00")):
            order, item = make_order(self.cust, self.seller, self.p, price=price, days_ago=days_ago)
            Order.objects.filter(pk=order.pk).update(created_at=NOW() - timedelta(days=days_ago))
        self.client.force_authenticate(self.seller)

    def test_default_is_unchanged(self):
        d = self.client.get("/api/seller/stats/").data
        self.assertIsNone(d["period"])
        self.assertEqual(len(d["chart"]), 7)
        self.assertEqual(d["revenue"], "600.00")

    def test_ranges_compare_with_previous_period(self):
        d = self.client.get("/api/seller/stats/", {"range": 30}).data
        p = d["period"]
        self.assertEqual((p["revenue"], p["orders"], p["granularity"]), ("100.00", 1, "day"))
        self.assertEqual(len(d["chart"]), 30)
        d = self.client.get("/api/seller/stats/", {"range": 90}).data
        self.assertEqual((d["period"]["revenue"], d["period"]["granularity"]), ("300.00", "week"))  # 100 + 200
        self.assertEqual(d["period"]["prev_revenue"], "300.00")  # the order 100 days ago falls in days 91-180
        self.assertEqual(self.client.get("/api/seller/stats/", {"range": 365}).data["period"]["granularity"], "month")
        self.assertEqual(self.client.get("/api/seller/stats/", {"range": 9999}).data["period"]["days"], 366)  # capped

    def test_custom_dates(self):
        a = (timezone.localdate() - timedelta(days=50)).isoformat()
        b = (timezone.localdate() - timedelta(days=40)).isoformat()
        d = self.client.get("/api/seller/stats/", {"date_from": a, "date_to": b}).data
        self.assertEqual(d["period"]["revenue"], "200.00")
        self.assertEqual(d["top_products"][0]["revenue"], "200.00")


class ChartDayTests(APITestCase):
    """The revenue chart must show real sales on the right local (Asia/Kolkata) day."""

    def setUp(self):
        self.seller = make_seller()
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Cust", role=Role.CUSTOMER)
        self.p = Product.objects.create(seller=self.seller, name="Lamp", price="100.00", stock=9)
        self.client.force_authenticate(self.seller)

    def _sale(self, created_at, price="100.00", status="pending"):
        order, _ = make_order(self.cust, self.seller, self.p, price=price, status=status)
        Order.objects.filter(pk=order.pk).update(created_at=created_at)

    def test_todays_sale_is_in_the_last_bar_for_default_and_ranged_views(self):
        self._sale(NOW())
        for params in ({}, {"range": 7}, {"range": 30}):
            chart = self.client.get("/api/seller/stats/", params).data["chart"]
            self.assertEqual(chart[-1]["date"], str(timezone.localdate()), params)
            self.assertEqual(chart[-1]["revenue"], "100.00", params)
            self.assertEqual(sum(float(d["revenue"]) for d in chart), 100.0, params)

    def test_late_night_order_counts_on_the_local_day(self):
        import datetime as dt
        day = timezone.localdate() - timedelta(days=2)
        just_after_midnight = timezone.make_aware(dt.datetime.combine(day, dt.time(0, 30)))  # 00:30 IST = previous day in UTC
        just_before_midnight = timezone.make_aware(dt.datetime.combine(day, dt.time(23, 45)))
        self._sale(just_after_midnight, "10.00")
        self._sale(just_before_midnight, "20.00")
        chart = {d["date"]: d["revenue"] for d in self.client.get("/api/seller/stats/", {"range": 7}).data["chart"]}
        self.assertEqual(chart[str(day)], "30.00")
        self.assertEqual(chart[str(day - timedelta(days=1))] if str(day - timedelta(days=1)) in chart else "0.00", "0.00")

    def test_period_totals_match_chart_and_cancelled_sales_are_ignored(self):
        self._sale(NOW(), "100.00")
        self._sale(NOW(), "50.00", status="cancelled")
        d = self.client.get("/api/seller/stats/", {"range": 7}).data
        self.assertEqual((d["period"]["revenue"], d["period"]["orders"], d["period"]["units"]), ("100.00", 1, 1))
        self.assertEqual(sum(float(x["revenue"]) for x in d["chart"]), 100.0)
