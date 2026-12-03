"""Admin analytics endpoint (/api/admin/analytics/)."""
from datetime import timedelta

from django.utils import timezone

from adminpanel.tests_phase2 import Base, make_order


class AnalyticsTests(Base):
    def get(self, rng="30d"):
        return self.client.get(f"/api/admin/analytics/?range={rng}")

    def test_only_admins_can_open_it(self):
        self.assertEqual(self.get().status_code, 401)
        self.login(self.customer)
        self.assertEqual(self.get().status_code, 403)
        self.login(self.seller)
        self.assertEqual(self.get().status_code, 403)

    def test_rejects_unknown_ranges(self):
        self.login(self.admin)
        self.assertIn(self.get("5y").status_code, (400, 422))

    def test_every_range_returns_a_full_set_of_buckets(self):
        self.login(self.admin)
        for rng, buckets in (("7d", 7), ("30d", 30), ("12m", 12)):
            data = self.get(rng).data
            self.assertEqual(len(data["trend"]), buckets, rng)
            self.assertEqual(len(data["signups"]), buckets, rng)
            self.assertEqual(len(data["category_series"]["rows"]), buckets, rng)
            self.assertEqual(data["granularity"], "month" if rng == "12m" else "day")
            self.assertEqual(len(data["heatmap"]), 7)

    def test_sales_totals_categories_products_and_sellers(self):
        make_order(self.customer, self.seller, self.product, qty=2)          # 200.00
        order, item = make_order(self.other, self.seller, self.product, qty=1, method="razorpay", payment_status="paid")  # 100.00
        self.login(self.admin)
        data = self.get("7d").data
        self.assertEqual(data["kpis"]["revenue"], 300.0)
        self.assertEqual(data["kpis"]["orders"], 2)
        self.assertEqual(data["kpis"]["units"], 3)
        self.assertEqual(data["kpis"]["aov"], 150.0)
        self.assertEqual(data["categories"][0], {"name": "Gadgets", "revenue": 300.0, "units": 3})
        self.assertEqual(data["top_products"][0]["name"], "Phone")
        self.assertEqual(data["top_sellers"][0]["revenue"], 300.0)
        self.assertEqual({p["method"] for p in data["payments"]}, {"cod", "razorpay"})
        self.assertEqual(sum(sum(row) for row in data["heatmap"]), 2)
        self.assertEqual(sum(t["revenue"] for t in data["trend"]), 300.0)
        self.assertEqual(data["trend"][-1]["orders"], 2)  # today is the last bucket

    def test_cancelled_items_are_not_sales_but_are_counted(self):
        make_order(self.customer, self.seller, self.product, qty=1)
        make_order(self.other, self.seller, self.product, qty=3, status="cancelled")
        self.login(self.admin)
        data = self.get("30d").data
        self.assertEqual(data["kpis"]["revenue"], 100.0)
        self.assertEqual(data["kpis"]["cancelled"], 1)
        self.assertEqual({s["status"]: s["count"] for s in data["status"]}, {"pending": 1, "cancelled": 1})

    def test_change_versus_previous_period(self):
        _, old = make_order(self.customer, self.seller, self.product, qty=1)      # 100 in the previous 7 days
        from shop.models import Order
        Order.objects.filter(pk=old.order_id).update(created_at=timezone.now() - timedelta(days=9))
        make_order(self.other, self.seller, self.product, qty=3)                  # 300 now
        self.login(self.admin)
        data = self.get("7d").data
        self.assertEqual(data["kpis"]["revenue"], 300.0)
        self.assertEqual(data["kpis"]["change"]["revenue"], 200.0)
        self.assertIsNone(self.get("12m").data["kpis"]["change"]["revenue"])  # nothing sold in the 12 months before

    def test_stock_snapshot_and_fast_movers(self):
        self.product.stock = 1
        self.product.save()
        make_order(self.customer, self.seller, self.product, qty=2)
        self.login(self.admin)
        stock = self.get("7d").data["stock"]
        self.assertEqual(stock["health"], {"healthy": 0, "low": 1, "out": 0})
        self.assertEqual(stock["by_category"][0]["name"], "Gadgets")
        self.assertEqual(stock["fast_movers"][0]["name"], "Phone")
        self.assertLess(stock["fast_movers"][0]["days_left"], 14)

    def test_earnings_only_for_full_admins(self):
        _, item = make_order(self.customer, self.seller, self.product, qty=2, status="delivered")
        item.delivered_at = timezone.now()
        item.save(update_fields=["delivered_at"])
        self.login(self.admin)
        fin = self.get("7d").data["finance"]
        self.assertEqual(fin["summary"], {"gross": 200.0, "commission": 20.0, "net": 180.0})  # 10% default commission
        self.assertEqual(fin["sellers"][0]["net"], 180.0)
        self.assertEqual(fin["trend"][-1]["commission"], 20.0)
        self.login(self.support)
        support = self.get("7d")
        self.assertEqual(support.status_code, 200)
        self.assertIsNone(support.data["finance"])
