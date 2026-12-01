"""Bulk product upload from a CSV file (seller side).

Columns (header names are not case-sensitive; only name and price are required):
  id, name, price, stock, category, description, images, options, active
  images  -> up to 6 image URLs separated by |        (first one is the cover photo)
  options -> sizes/colours with stock, e.g.  S:5|M:3  (stock then equals the total of the options)
  active  -> yes / no
A row updates an existing product when `id` (or, failing that, the exact name) matches one of the seller's
products; blank cells keep the current value. Otherwise it creates a new product.
"""
import csv
import io

from django.db import transaction
from django.http import HttpResponse
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from shop.serializers import BusinessError
from users.permissions import IsSeller

from .models import Category, Product
from .serializers import MAX_GALLERY, MAX_VARIANTS, ProductSerializer

MAX_BYTES = 1024 * 1024
MAX_ROWS = 500
COLUMNS = ["id", "name", "price", "stock", "category", "description", "images", "options", "active"]
ALIASES = {"product": "name", "product name": "name", "title": "name", "mrp": "price", "quantity": "stock", "qty": "stock",
           "image": "images", "image_url": "images", "image urls": "images", "variants": "options", "is_active": "active",
           "desc": "description", "category name": "category"}
TRUE, FALSE = {"yes", "y", "true", "1", "active"}, {"no", "n", "false", "0", "inactive", "hidden"}

TEMPLATE_ROWS = [
    ["", "Cotton T-shirt", "499", "", "Fashion", "Soft 100% cotton tee", "https://example.com/tee-front.jpg|https://example.com/tee-back.jpg", "S:10|M:15|L:8", "yes"],
    ["", "Steel water bottle", "349.50", "40", "Home", "1 litre, keeps drinks cold for 24 hours", "https://example.com/bottle.jpg", "", "yes"],
]


def decode(raw):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise BusinessError("Couldn't read the file. Save it as CSV (UTF-8) and try again.")


def read_rows(upload):
    if upload is None:
        raise BusinessError("Choose a CSV file to upload.")
    if upload.size > MAX_BYTES:
        raise BusinessError("The file is too big. Keep it under 1 MB.")
    text = decode(upload.read())
    first = text.lstrip("\ufeff").split("\n", 1)[0]
    delimiter = max(",;\t", key=first.count)  # Excel in some regions saves CSV with semicolons
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration:
        raise BusinessError("The file is empty.")
    names = []
    for h in header:
        key = " ".join(h.strip().lower().split())
        names.append(ALIASES.get(key, key))
    if "name" not in names or "price" not in names:
        raise BusinessError("The first row must be a header with at least these columns: name, price.")
    rows = []
    for line, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        rows.append((line, {n: (cells[i].strip() if i < len(cells) else "") for i, n in enumerate(names)}))
    if not rows:
        raise BusinessError("The file has a header but no products.")
    if len(rows) > MAX_ROWS:
        raise BusinessError(f"Upload at most {MAX_ROWS} products at a time.")
    return rows


def parse_options(text):
    out = []
    for part in [p.strip() for p in text.split("|") if p.strip()]:
        label, sep, stock = part.rpartition(":")
        if not sep or not label.strip() or not stock.strip().isdigit():
            raise ValueError(f"Option '{part}' should look like S:10 (name:stock).")
        out.append({"label": " ".join(label.split()), "stock": int(stock)})
    if len(out) > MAX_VARIANTS:
        raise ValueError(f"Use at most {MAX_VARIANTS} options.")
    return out


def flatten(errors):
    out = []
    for field, msgs in errors.items():
        msgs = msgs if isinstance(msgs, (list, tuple)) else [msgs]
        for m in msgs:
            out.append(f"{field}: {m}" if field not in ("non_field_errors",) else str(m))
    return out


def plan_row(seller, row, mine_by_id, mine_by_name, categories, seen):
    """Work out what to do with one CSV row. Returns (action, instance, data, errors)."""
    errors = []
    data = {}
    instance = None
    if row.get("id"):
        instance = mine_by_id.get(int(row["id"])) if row["id"].isdigit() else None
        if instance is None:
            errors.append("id: no product with this id in your store.")
    elif row.get("name"):
        matches = mine_by_name.get(row["name"].lower(), [])
        if len(matches) > 1:
            errors.append("name: you have several products with this name; use the id column.")
        elif matches:
            instance = matches[0]
    key = ("id", instance.id) if instance else ("name", row.get("name", "").lower())
    if key in seen:
        errors.append("This product appears more than once in the file.")
    seen.add(key)

    for field in ("name", "price", "stock", "description"):
        if row.get(field, "") != "":
            data[field] = row[field]
    if row.get("category"):
        cat = categories.get(row["category"].lower())
        if cat is None:
            errors.append(f"category: '{row['category']}' is not a category on the store.")
        else:
            data["category"] = cat.id
    if row.get("active"):
        v = row["active"].lower()
        if v in TRUE:
            data["is_active"] = True
        elif v in FALSE:
            data["is_active"] = False
        else:
            errors.append("active: use yes or no.")
    if row.get("images"):
        urls = [u.strip() for u in row["images"].replace("\n", "|").split("|") if u.strip()]
        if len(urls) > MAX_GALLERY:
            errors.append(f"images: at most {MAX_GALLERY} images.")
        data["gallery_urls"] = urls
    if row.get("options"):
        try:
            options = parse_options(row["options"])
            if instance:  # keep existing option rows (and customers' carts) when the label already exists
                existing = {v.label.lower(): v.id for v in instance.variants.all()}
                for o in options:
                    if o["label"].lower() in existing:
                        o["id"] = existing[o["label"].lower()]
            data["variants"] = options
        except ValueError as exc:
            errors.append(f"options: {exc}")
    if instance is None and not row.get("name"):
        errors.append("name: required.")
    if instance is None and not row.get("price"):
        errors.append("price: required for a new product.")
    return ("update" if instance else "create"), instance, data, errors


class SellerProductImportView(APIView):
    """POST a CSV as `file`. mode=preview (default) only checks it; mode=apply saves the valid rows."""

    permission_classes = [IsSeller]
    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "bulk_import"

    def post(self, request):
        mode = request.data.get("mode", "preview")
        if mode not in ("preview", "apply"):
            raise BusinessError("mode must be preview or apply.")
        rows = read_rows(request.FILES.get("file"))
        seller = request.user
        mine = list(Product.objects.filter(seller=seller).prefetch_related("variants"))
        mine_by_id = {p.id: p for p in mine}
        mine_by_name = {}
        for p in mine:
            mine_by_name.setdefault(p.name.lower(), []).append(p)
        categories = {}
        for c in Category.objects.all():
            categories[c.name.lower()] = c
            categories.setdefault(c.slug.lower(), c)

        seen, results = set(), []
        for line, row in rows:
            action, instance, data, errors = plan_row(seller, row, mine_by_id, mine_by_name, categories, seen)
            serializer = None
            if not errors:
                serializer = ProductSerializer(instance, data=data, partial=instance is not None, context={"request": request})
                if not serializer.is_valid():
                    errors = flatten(serializer.errors)
            result = {"line": line, "name": row.get("name") or (instance.name if instance else ""), "action": "error" if errors else action,
                      "errors": errors, "saved": False}
            if not errors and mode == "apply":
                try:
                    with transaction.atomic():
                        saved = serializer.save() if instance else serializer.save(seller=seller)
                    result["saved"] = True
                    result["id"] = saved.id
                except Exception:  # one bad row must never block the others
                    result.update(action="error", errors=["Couldn't save this row. Check the values and try again."])
            results.append(result)

        summary = {"total": len(results), "create": sum(r["action"] == "create" for r in results),
                   "update": sum(r["action"] == "update" for r in results), "errors": sum(r["action"] == "error" for r in results),
                   "saved": sum(r["saved"] for r in results), "applied": mode == "apply"}
        return Response({"summary": summary, "rows": results})


class SellerProductTemplateView(APIView):
    permission_classes = [IsSeller]

    def get(self, request):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="smartcart-products-template.csv"'
        response.write("\ufeff")
        w = csv.writer(response)
        w.writerow(COLUMNS)
        w.writerows(TEMPLATE_ROWS)
        return response
