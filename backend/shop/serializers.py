import re

from rest_framework import serializers
from rest_framework.exceptions import APIException
from decimal import Decimal
from catalog.pricing import load_active_offers, price_info
from catalog.serializers import ProductSerializer

from .cancellation import customer_cancel_block

from .models import (
    CartItem,
    Order,
    OrderItem,
    ShippingAddress,
    SellerNotification,
    Coupon,
)


class BusinessError(APIException):
    """Valid request, but breaks a business rule."""
    status_code = 422
    default_detail = "Request could not be completed."


class CartItemSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    line_total = serializers.SerializerMethodField()
    variant = serializers.SerializerMethodField()
    # How many of this exact option can be bought (the option's stock, or the product's when it has none).
    available = serializers.SerializerMethodField()

    class Meta:
        model = CartItem
        fields = ("id", "quantity", "product", "variant", "available", "line_total")

    def get_variant(self, obj):
        v = obj.variant
        return {"id": v.id, "label": v.label, "stock": v.stock} if v else None

    def get_available(self, obj):
        return obj.variant.stock if obj.variant_id else obj.product.stock

    def get_line_total(self, obj):
        # Festival offers are loaded once per request and cached on the root serializer.
        root = self.root
        if not hasattr(root, "_offer_rules"):
            root._offer_rules = load_active_offers()
        return f"{price_info(obj.product, root._offer_rules)['sale_price'] * obj.quantity:.2f}"


class CartAddSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
    variant_id = serializers.IntegerField(required=False, allow_null=True)
    quantity = serializers.IntegerField(
        min_value=1,
        max_value=99,
        default=1,
    )


class CartUpdateSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=99)


class OrderItemSerializer(serializers.ModelSerializer):
    line_total = serializers.SerializerMethodField()
    return_info = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = (
            "id",
            "product",
            "name",
            "variant_label",
            "image_url",
            "price",
            "list_price",
            "offer_name",
            "quantity",
            "line_total",
            "return_info",
            "status",
            "status_updated_at",
            "confirmed_at",
            "processing_at",
            "shipped_at",
            "out_for_delivery_at",
            "delivered_at",
            "cancelled_at",
            "cancelled_by",
            "cancel_reason",
            "cancel_note",
            "refund_amount",
        )

    def get_line_total(self, obj):
        return f"{obj.line_total:.2f}"

    def get_return_info(self, obj):
        from .returns import return_info, return_window_days

        root = self.root
        if not hasattr(root, "_return_window"):
            root._return_window = return_window_days()
        return return_info(obj, root._return_window, list(obj.returns.all()))


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    code = serializers.CharField(read_only=True)
    status = serializers.SerializerMethodField()
    can_cancel = serializers.SerializerMethodField()
    cancel_blocked_reason = serializers.SerializerMethodField()
    refund_total = serializers.SerializerMethodField()
    offer_savings = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            "id",
            "code",
            "status",
            "can_cancel",
            "cancel_blocked_reason",
            "refund_total",
            "offer_savings",
            "total",
            "subtotal",
            "discount_amount",
            "shipping_fee",
            "coupon_code",
            "coupon_reserved",
            "payment_method",
            "payment_status",
            "payment_reference",
            "shipping_name",
            "phone",
            "email",
            "address",
            "house_building",
            "street",
            "locality",
            "city",
            "state",
            "postal_code",
            "delivery_instructions",
            "latitude",
            "longitude",
            "created_at",
            "items",
        )

    def get_can_cancel(self, obj):
        return customer_cancel_block(obj, list(obj.items.all())) is None

    def get_cancel_blocked_reason(self, obj):
        return customer_cancel_block(obj, list(obj.items.all()))

    def get_refund_total(self, obj):
        return f"{sum((i.refund_amount for i in obj.items.all()), Decimal('0.00')):.2f}"

    def get_offer_savings(self, obj):
        saved = sum(((i.list_price - i.price) * i.quantity for i in obj.items.all() if i.list_price and i.status != "cancelled"), Decimal("0.00"))
        return f"{saved:.2f}"

    def get_status(self, obj):
        statuses = {item.status for item in obj.items.all()}

        if not statuses:
            return "pending"

        if statuses == {"cancelled"}:
            return "cancelled"

        statuses.discard("cancelled")

        if not statuses:
            return "cancelled"

        # Return the least advanced active status when items
        # from different sellers are at different stages.
        priority = [
            "pending",
            "confirmed",
            "processing",
            "shipped",
            "out_for_delivery",
            "delivered",
        ]

        for status in priority:
            if status in statuses:
                return status

        return "pending"


class CheckoutSerializer(serializers.Serializer):
    shipping_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20)
    address = serializers.CharField(max_length=300)
    city = serializers.CharField(max_length=100)
    postal_code = serializers.CharField(max_length=20)

    payment_method = serializers.ChoiceField(
        choices=["cod", "razorpay", "upi_qr"],
        default="cod",
    )

    coupon_code = serializers.CharField(
        max_length=40,
        required=False,
        allow_blank=True,
    )
    email = serializers.EmailField(required=False, allow_blank=True)
    house_building = serializers.CharField(
        max_length=160,
        required=False,
        allow_blank=True,
    )
    street = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
    )
    locality = serializers.CharField(
        max_length=160,
        required=False,
        allow_blank=True,
    )
    state = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
    )
    delivery_instructions = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
    )
    latitude = serializers.DecimalField(
        max_digits=9, decimal_places=6, required=False, allow_null=True,
        min_value=Decimal("-90"), max_value=Decimal("90"),
    )
    longitude = serializers.DecimalField(
        max_digits=9, decimal_places=6, required=False, allow_null=True,
        min_value=Decimal("-180"), max_value=Decimal("180"),
    )

    def validate(self, attrs):
        # A pin needs both halves; a lone latitude would be meaningless.
        if (attrs.get("latitude") is None) != (attrs.get("longitude") is None):
            raise serializers.ValidationError("Drop the pin again: location needs both latitude and longitude.")
        return attrs

    def validate_postal_code(self, value):
        if not re.fullmatch(r"[0-9A-Za-z -]{4,10}", value.strip()):
            raise serializers.ValidationError(
                "Enter a valid PIN/postal code."
            )
        return value.strip()

    def validate_phone(self, value):
        if not re.fullmatch(r"\+?[0-9 \-()]{7,20}", value):
            raise serializers.ValidationError(
                "Enter a valid phone number."
            )
        return value


class SellerOrderItemSerializer(serializers.ModelSerializer):
    order_code = serializers.CharField(source="order.code")
    created_at = serializers.DateTimeField(source="order.created_at")
    customer = serializers.CharField(source="order.user.name")
    ship_to = serializers.SerializerMethodField()
    line_total = serializers.SerializerMethodField()
    payment_method = serializers.CharField(source="order.payment_method")
    payment_status = serializers.CharField(source="order.payment_status")
    has_shipment = serializers.SerializerMethodField()
    order_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = OrderItem
        fields = (
            "id",
            "order_id",
            "has_shipment",
            "order_code",
            "created_at",
            "customer",
            "ship_to",
            "name",
            "image_url",
            "product",
            "price",
            "offer_name",
            "quantity",
            "line_total",
            "status",
            "status_updated_at",
            "confirmed_at",
            "processing_at",
            "shipped_at",
            "out_for_delivery_at",
            "delivered_at",
            "cancelled_by",
            "cancel_reason",
            "cancel_note",
            "refund_amount",
            "payment_method",
            "payment_status",
        )

    def get_ship_to(self, obj):
        order = obj.order
        return (
            f"{order.shipping_name}, {order.address}, "
            f"{order.city} {order.postal_code} · {order.phone}"
        )

    def get_line_total(self, obj):
        return f"{obj.line_total:.2f}"

    def get_has_shipment(self, obj):
        # Uses the prefetch from seller_items(); a delivery partner owns the last mile once this is true.
        return any(s.status != "cancelled" for s in obj.shipments.all())


class CouponSerializer(serializers.ModelSerializer):
    discount_value = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    minimum_order_value = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
    )

    class Meta:
        model = Coupon
        fields = (
            "id",
            "code",
            "discount_type",
            "discount_value",
            "minimum_order_value",
            "expires_at",
            "usage_limit",
            "usage_count",
            "reserved_count",
            "is_active",
            "seller",
            "created_at",
        )
        read_only_fields = (
            "id",
            "usage_count",
            "reserved_count",
            "seller",
            "created_at",
        )

    def validate_code(self, value):
        return value.strip().upper()

    def validate(self, attrs):
        discount_type = attrs.get(
            "discount_type",
            getattr(self.instance, "discount_type", None),
        )
        value = attrs.get(
            "discount_value",
            getattr(self.instance, "discount_value", None),
        )

        if value is not None and value <= 0:
            raise serializers.ValidationError({
                "discount_value": "Discount must be greater than zero."
            })

        if (
            discount_type == "percentage"
            and value is not None
            and value > 100
        ):
            raise serializers.ValidationError({
                "discount_value": "Percentage discount cannot exceed 100."
            })

        return attrs


class ShippingAddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShippingAddress
        exclude = ("user",)
        read_only_fields = ("id", "created_at", "updated_at")

    def validate(self, attrs):
        lat = attrs.get("latitude", getattr(self.instance, "latitude", None))
        lng = attrs.get("longitude", getattr(self.instance, "longitude", None))
        if (lat is None) != (lng is None):
            raise serializers.ValidationError("Location needs both latitude and longitude.")
        for value, limit, name in ((lat, 90, "latitude"), (lng, 180, "longitude")):
            if value is not None and abs(value) > limit:
                raise serializers.ValidationError({name: "Out of range."})
        return attrs

    def validate_phone(self, value):
        if not re.fullmatch(r"\+?[0-9 ()-]{7,20}", value):
            raise serializers.ValidationError(
                "Enter a valid phone number."
            )
        return value

    def validate_postal_code(self, value):
        if not re.fullmatch(r"[1-9][0-9]{5}", value.strip()):
            raise serializers.ValidationError(
                "Enter a valid 6-digit Indian PIN code."
            )
        return value.strip()


class SellerNotificationSerializer(serializers.ModelSerializer):
    order_code = serializers.CharField(
        source="order.code",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = SellerNotification
        fields = (
            "id",
            "title",
            "message",
            "order",
            "order_code",
            "is_read",
            "created_at",
        )
        read_only_fields = fields