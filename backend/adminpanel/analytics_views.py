"""Admin analytics: one endpoint that feeds the Analytics page (trends, categories, sellers, stock, earnings).

GET /api/admin/analytics/?range=7d|30d|12m
Days are grouped in Python (not SQL) so it behaves the same on MySQL without time-zone tables and on PostgreSQL.
Cancelled items never count as sales. Seller earnings and commission are only sent to full (super) admins.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from shop.models import OrderItem
from shop.serializers import BusinessError
from users.deletion import real_users
from users.models import Role, SellerProfile, User

from .models import AdminLevel
from .permissions import IsAnyAdmin, admin_level
from .views import LINE, LOW_STOCK

RANGES = {"7d": ("day", 7), "30d": ("day", 30), "12m": ("month", 12)}
CENT = Decimal("0.01")
TOP_N = 8
UNCATEGORISED = "Uncategorised"
STOCK_VALUE = ExpressionWrapper(F("stock") * F("price"), output_field=DecimalField(max_digits=16, decimal_places=2))


def num(value):
    return float(Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP))


def month_start(day, back=0):
    """First day of the month, `back` months before `day`'s month."""
    y, m0 = divmod(day.year * 12 + (day.month - 1) - back, 12)
    return date(y, m0 + 1, 1)


def aware(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def build_window(rng, today):
    gran, n = RANGES[rng]
    if gran == "day":
        start = today - timedelta(days=n - 1)
        end = today + timedelta(days=1)
        prev_start, prev_end = start - timedelta(days=n), start
        buckets = [start + timedelta(days=i) for i in range(n)]
    else:
        start = month_start(today, n - 1)
        end = month_start(today, -1)
        prev_start, prev_end = month_start(today, 2 * n - 1), start
        buckets = [month_start(today, n - 1 - i) for i in range(n)]
    return gran, start, end, prev_start, prev_end, buckets


def pct_change(now, before):
    if not before:
        return None
    return round((now - before) / before * 100, 1)


class AdminAnalyticsView(APIView):
    permission_classes = [IsAnyAdmin]

    def get(self, request):
        rng = request.query_params.get("range", "30d")
        if rng not in RANGES:
            raise BusinessError("range must be 7d, 30d or 12m.")
        today = timezone.localdate()
        gran, start, end, prev_start, prev_end, buckets = build_window(rng, today)
        ws, we = aware(start), aware(end)
        key = (lambda d: d) if gran == "day" else (lambda d: d.replace(day=1))
        is_super = admin_level(request.user) == AdminLevel.SUPER

        trend = {b: {"revenue": Decimal("0"), "units": 0, "orders": set(), "cancelled": 0} for b in buckets}
        cat_rev, cat_units = defaultdict(Decimal), defaultdict(int)
        cat_by_bucket = defaultdict(lambda: defaultdict(Decimal))
        products = defaultdict(lambda: {"name": "", "units": 0, "revenue": Decimal("0")})
        sellers = defaultdict(lambda: {"name": "", "units": 0, "revenue": Decimal("0"), "orders": set()})
        status_counts = defaultdict(int)
        pay = defaultdict(lambda: {"orders": set(), "revenue": Decimal("0")})
        heat = [[0] * 8 for _ in range(7)]  # weekday (Mon=0) x 3-hour block
        seen_orders = set()

        rows = (OrderItem.objects.filter(order__created_at__gte=ws, order__created_at__lt=we).order_by()
                .values_list("order_id", "order__created_at", "order__payment_method", "status", "price", "quantity",
                             "seller_id", "seller__name", "product_id", "name", "product__category__name"))
        for oid, created, method, status, price, qty, sid, sname, pid, pname, cname in rows.iterator(chunk_size=2000):
            local = timezone.localtime(created)
            b = key(local.date())
            if b not in trend:
                continue
            status_counts[status] += 1
            if status == OrderItem.Status.CANCELLED:
                trend[b]["cancelled"] += 1
                continue
            line = price * qty
            cname = cname or UNCATEGORISED
            t = trend[b]
            t["revenue"] += line
            t["units"] += qty
            t["orders"].add(oid)
            cat_rev[cname] += line
            cat_units[cname] += qty
            cat_by_bucket[b][cname] += line
            p = products[pid or f"name:{pname}"]
            p["name"] = pname
            p["units"] += qty
            p["revenue"] += line
            if sid:
                s = sellers[sid]
                s["name"] = sname or "Seller"
                s["units"] += qty
                s["revenue"] += line
                s["orders"].add(oid)
            if oid not in seen_orders:
                seen_orders.add(oid)
                heat[local.weekday()][local.hour // 3] += 1
            pm = pay[method or "unknown"]
            pm["orders"].add(oid)
            pm["revenue"] += line

        total_rev = sum((t["revenue"] for t in trend.values()), Decimal("0"))
        total_units = sum(t["units"] for t in trend.values())
        total_orders = len(seen_orders)
        aov = (total_rev / total_orders) if total_orders else Decimal("0")

        live = OrderItem.objects.exclude(status=OrderItem.Status.CANCELLED)
        prev = live.filter(order__created_at__gte=aware(prev_start), order__created_at__lt=aware(prev_end)).aggregate(
            rev=Sum(LINE), units=Sum("quantity"), orders=Count("order_id", distinct=True))
        prev_rev, prev_units, prev_orders = prev["rev"] or Decimal("0"), prev["units"] or 0, prev["orders"] or 0
        prev_aov = (prev_rev / prev_orders) if prev_orders else Decimal("0")

        # Categories: top 6 by revenue + "Other"; the stacked chart uses the same names.
        ranked = sorted(cat_rev, key=lambda c: cat_rev[c], reverse=True)
        top_cats, other_cats = ranked[:6], set(ranked[6:])
        categories = [{"name": c, "revenue": num(cat_rev[c]), "units": cat_units[c]} for c in top_cats]
        if other_cats:
            categories.append({"name": "Other", "revenue": num(sum(cat_rev[c] for c in other_cats)),
                               "units": sum(cat_units[c] for c in other_cats)})
        series_names = [c["name"] for c in categories]
        series_rows = []
        for b in buckets:
            vals = defaultdict(Decimal)
            for c, v in cat_by_bucket.get(b, {}).items():
                vals["Other" if c in other_cats else c] += v
            series_rows.append({"date": str(b), "values": {n: num(vals.get(n)) for n in series_names}})

        top_products = sorted(products.values(), key=lambda p: (p["units"], p["revenue"]), reverse=True)[:TOP_N]
        top_sellers = sorted(sellers.values(), key=lambda s: s["revenue"], reverse=True)[:TOP_N]

        # New accounts per period
        signups = {b: {"customers": 0, "sellers": 0} for b in buckets}
        for created, role in real_users(User.objects.all()).filter(created_at__gte=ws, created_at__lt=we, role__in=(Role.CUSTOMER, Role.SELLER)).values_list("created_at", "role"):
            b = key(timezone.localtime(created).date())
            if b in signups:
                signups[b]["sellers" if role == Role.SELLER else "customers"] += 1

        payload = {
            "range": rng, "granularity": gran, "from": str(start), "to": str(today),
            "kpis": {
                "revenue": num(total_rev), "orders": total_orders, "units": total_units, "aov": num(aov),
                "cancelled": sum(t["cancelled"] for t in trend.values()),
                "change": {"revenue": pct_change(total_rev, prev_rev), "orders": pct_change(total_orders, prev_orders),
                           "units": pct_change(total_units, prev_units), "aov": pct_change(aov, prev_aov)},
            },
            "trend": [{"date": str(b), "revenue": num(t["revenue"]), "orders": len(t["orders"]), "units": t["units"], "cancelled": t["cancelled"]}
                      for b, t in trend.items()],
            "categories": categories,
            "category_series": {"names": series_names, "rows": series_rows},
            "top_products": [{"name": p["name"], "units": p["units"], "revenue": num(p["revenue"])} for p in top_products],
            "top_sellers": [{"name": s["name"], "units": s["units"], "orders": len(s["orders"]), "revenue": num(s["revenue"])} for s in top_sellers],
            "status": [{"status": k, "count": v} for k, v in sorted(status_counts.items(), key=lambda kv: -kv[1])],
            "payments": [{"method": k, "orders": len(v["orders"]), "revenue": num(v["revenue"])} for k, v in sorted(pay.items(), key=lambda kv: -len(kv[1]["orders"]))],
            "heatmap": heat,
            "signups": [{"date": str(b), **v} for b, v in signups.items()],
            "stock": self.stock_snapshot(products, (today - start).days + 1),
            "finance": self.finance(ws, we, key, buckets) if is_super else None,
        }
        return Response(payload)

    def stock_snapshot(self, sold, days):
        """Where inventory stands right now, and which fast sellers will run out soonest."""
        active = Product.objects.filter(is_active=True)
        health = {"healthy": active.filter(stock__gt=LOW_STOCK).count(),
                  "low": active.filter(stock__gt=0, stock__lte=LOW_STOCK).count(),
                  "out": active.filter(stock=0).count()}
        by_cat = (active.order_by().values("category__name").annotate(units=Sum("stock"), value=Sum(STOCK_VALUE), products=Count("id"))
                  .order_by("-value")[:TOP_N])
        movers = []
        ids = [pid for pid in sold if isinstance(pid, int)]
        info = {p["id"]: p for p in Product.objects.filter(id__in=ids).values("id", "name", "stock", "seller__name")}
        for pid in ids:
            data, p = sold[pid], info.get(pid)
            if not p or not data["units"]:
                continue
            per_day = data["units"] / max(days, 1)
            cover = p["stock"] / per_day if per_day else None
            if cover is not None and cover <= 14:
                movers.append({"name": p["name"], "seller": p["seller__name"], "stock": p["stock"], "sold": data["units"],
                               "days_left": round(cover, 1)})
        movers.sort(key=lambda m: (m["days_left"], -m["sold"]))
        return {"threshold": LOW_STOCK, "health": health,
                "by_category": [{"name": r["category__name"] or UNCATEGORISED, "units": r["units"] or 0, "value": num(r["value"]), "products": r["products"]} for r in by_cat],
                "fast_movers": movers[:TOP_N]}

    def finance(self, ws, we, key, buckets):
        """Money the platform and each seller earned on items *delivered* in the period (before returns)."""
        profiles = {p["user_id"]: p for p in SellerProfile.objects.values("user_id", "commission_rate", "store_name", "user__name")}
        per_seller = defaultdict(lambda: {"gross": Decimal("0"), "commission": Decimal("0")})
        per_bucket = {b: {"gross": Decimal("0"), "commission": Decimal("0")} for b in buckets}
        rows = (OrderItem.objects.filter(status=OrderItem.Status.DELIVERED, delivered_at__gte=ws, delivered_at__lt=we, seller__isnull=False)
                .order_by().values_list("delivered_at", "seller_id", "price", "quantity", "commission_rate"))
        for delivered, sid, price, qty, saved_rate in rows.iterator(chunk_size=2000):
            b = key(timezone.localtime(delivered).date())
            if b not in per_bucket:
                continue
            gross = price * qty
            rate = saved_rate if saved_rate is not None else profiles.get(sid, {}).get("commission_rate", Decimal("10.00"))
            commission = (gross * rate / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
            for target in (per_seller[sid], per_bucket[b]):
                target["gross"] += gross
                target["commission"] += commission
        gross = sum((v["gross"] for v in per_seller.values()), Decimal("0"))
        commission = sum((v["commission"] for v in per_seller.values()), Decimal("0"))
        top = sorted(per_seller.items(), key=lambda kv: kv[1]["gross"], reverse=True)[:TOP_N]
        return {
            "summary": {"gross": num(gross), "commission": num(commission), "net": num(gross - commission)},
            "sellers": [{"name": profiles.get(sid, {}).get("store_name") or profiles.get(sid, {}).get("user__name") or "Seller",
                         "gross": num(v["gross"]), "commission": num(v["commission"]), "net": num(v["gross"] - v["commission"])} for sid, v in top],
            "trend": [{"date": str(b), "gross": num(v["gross"]), "commission": num(v["commission"])} for b, v in per_bucket.items()],
        }
