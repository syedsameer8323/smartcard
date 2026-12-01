from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from .models import Category, FestivalOffer, Product, ProductImage, ProductVariant
from .pricing import load_active_offers, price_info


MAX_GALLERY = 6
MAX_VARIANTS = 20


class VariantSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = ("id", "label", "stock", "in_stock")

    def get_in_stock(self, obj):
        return obj.stock > 0

    def validate_label(self, value):
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Give each option a name, e.g. 'M' or 'Red'.")
        return value


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "name", "slug", "icon")


class ProductSerializer(serializers.ModelSerializer):
    """Used for reading (public) and writing (seller). Seller is always taken from the request."""

    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.all(), required=False, allow_null=True)
    category_detail = CategorySerializer(source="category", read_only=True)
    seller_name = serializers.CharField(source="seller.name", read_only=True)
    in_stock = serializers.SerializerMethodField()
    sale_price = serializers.SerializerMethodField()
    discount_percent = serializers.SerializerMethodField()
    offer = serializers.SerializerMethodField()
    # Cover photo first, then the extra gallery photos. Sellers write the whole list through gallery_urls.
    images = serializers.SerializerMethodField()
    variants = VariantSerializer(many=True, required=False)
    gallery_urls = serializers.ListField(child=serializers.URLField(max_length=500), required=False, write_only=True,
                                         max_length=MAX_GALLERY)

    class Meta:
        model = Product
        fields = ("id", "name", "description", "price", "sale_price", "discount_percent", "offer", "stock",
                  "image_url", "images", "gallery_urls", "variants", "is_active", "category", "category_detail", "seller_name",
                  "in_stock", "created_at", "admin_hidden", "admin_hidden_reason", "rating_avg", "rating_count")
        read_only_fields = ("id", "created_at", "admin_hidden", "admin_hidden_reason", "rating_avg", "rating_count")

    def get_images(self, obj):
        urls = [obj.image_url] if obj.image_url else []
        urls += [i.url for i in obj.images.all() if i.url not in urls]
        return urls

    def _save_gallery(self, product, urls):
        product.images.all().delete()
        extras = [u for n, u in enumerate(urls[1:], 1) if u != urls[0] and u not in urls[1:n]]
        ProductImage.objects.bulk_create([ProductImage(product=product, url=u, sort_order=n) for n, u in enumerate(extras)])

    def validate_variants(self, items):
        if len(items) > MAX_VARIANTS:
            raise serializers.ValidationError(f"You can add up to {MAX_VARIANTS} options.")
        labels = [v["label"].lower() for v in items]
        if len(set(labels)) != len(labels):
            raise serializers.ValidationError("Each option name must be different.")
        return items

    def _save_variants(self, product, items):
        """Make the product's options match `items`, then set Product.stock to their total."""
        keep = []
        existing = {v.id: v for v in product.variants.all()}
        for n, row in enumerate(items):
            v = existing.get(row.get("id"))
            if v is None:
                v = ProductVariant(product=product)
            v.label, v.stock, v.sort_order = row["label"], row["stock"], n
            v.save()
            keep.append(v.id)
        product.variants.exclude(id__in=keep).delete()
        if items:
            product.stock = sum(row["stock"] for row in items)
            product.save(update_fields=["stock", "updated_at"])

    def create(self, validated_data):
        variants = validated_data.pop("variants", None)
        urls = validated_data.pop("gallery_urls", None)
        if urls is not None:
            validated_data["image_url"] = urls[0] if urls else ""
        product = super().create(validated_data)
        if urls is not None:
            self._save_gallery(product, urls)
        if variants:
            self._save_variants(product, variants)
        return product

    def update(self, instance, validated_data):
        variants = validated_data.pop("variants", None)
        was_in_stock = instance.stock > 0
        urls = validated_data.pop("gallery_urls", None)
        if urls is not None:
            validated_data["image_url"] = urls[0] if urls else ""
        product = super().update(instance, validated_data)
        if urls is not None:
            self._save_gallery(product, urls)
        if variants is not None:
            self._save_variants(product, variants)
        if not was_in_stock and product.stock > 0:
            from shop.stock_alerts import schedule_back_in_stock  # imported here: shop imports this module

            schedule_back_in_stock(product.pk)
        return product

    def get_in_stock(self, obj):
        return obj.stock > 0

    def _rules(self):
        # Live offers are loaded once per request (cached on the root serializer), not once per product.
        root = self.root
        if not hasattr(root, "_offer_rules"):
            root._offer_rules = load_active_offers()
        return root._offer_rules

    def get_sale_price(self, obj):
        return f"{price_info(obj, self._rules())['sale_price']:.2f}"

    def get_discount_percent(self, obj):
        percent = price_info(obj, self._rules())["percent"]
        return None if percent is None else f"{percent.normalize():f}"

    def get_offer(self, obj):
        rule = price_info(obj, self._rules())["rule"]
        if not rule:
            return None
        return {"name": rule.name, "festival": rule.festival, "ends_at": rule.ends_at}


class FestivalOfferSerializer(serializers.ModelSerializer):
    """Seller-facing: create / edit a festival sale."""

    discount_percent = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("1"), max_value=Decimal("90"))
    product_ids = serializers.PrimaryKeyRelatedField(many=True, queryset=Product.objects.all(), source="products", required=False)
    status = serializers.CharField(read_only=True)
    product_count = serializers.SerializerMethodField()
    product_names = serializers.SerializerMethodField()

    class Meta:
        model = FestivalOffer
        fields = ("id", "name", "festival", "discount_percent", "starts_at", "ends_at", "is_active", "apply_to_all",
                  "product_ids", "product_count", "product_names", "status", "created_at")
        read_only_fields = ("id", "created_at")

    def get_product_count(self, obj):
        return obj.products.count() if not obj.apply_to_all else obj.seller.products.filter(is_active=True).count()

    def get_product_names(self, obj):
        if obj.apply_to_all:
            return []
        return [p.name for p in obj.products.all()[:3]]

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError("Give the sale a name of at least 3 characters.")
        return value

    def validate_product_ids(self, products):
        user = self.context["request"].user
        if any(p.seller_id != user.id for p in products):
            raise serializers.ValidationError("You can only include your own products.")
        return products

    def validate(self, attrs):
        inst = self.instance
        starts = attrs.get("starts_at", getattr(inst, "starts_at", None))
        ends = attrs.get("ends_at", getattr(inst, "ends_at", None))
        if starts and ends and ends <= starts:
            raise serializers.ValidationError({"ends_at": "The sale must end after it starts."})
        if inst is None and ends and ends <= timezone.now():
            raise serializers.ValidationError({"ends_at": "Choose an end date and time in the future."})
        apply_all = attrs.get("apply_to_all", getattr(inst, "apply_to_all", True))
        if apply_all:
            attrs["products"] = []
        else:
            chosen = attrs["products"] if "products" in attrs else (list(inst.products.all()) if inst else [])
            if not chosen:
                raise serializers.ValidationError({"product_ids": "Select at least one product, or apply the sale to all your products."})
        return attrs
