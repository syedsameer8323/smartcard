"""Return / replacement endpoints for customers and sellers."""
from django.db import transaction
from shop.dblocks import lock_rows
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from users.activity import record_activity
from users.models import UserActivity
from users.permissions import IsCustomer, IsSeller

from . import returns
from .models import ReturnRequest
from .serializers import BusinessError


class ReturnSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    reason_label = serializers.CharField(source="get_reason_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    item = serializers.SerializerMethodField()
    order_id = serializers.IntegerField(source="order_item.order_id", read_only=True)
    order_code = serializers.CharField(source="order_item.order.code", read_only=True)
    customer_name = serializers.CharField(source="user.name", read_only=True)
    seller_name = serializers.SerializerMethodField()
    payout = serializers.SerializerMethodField()
    needs_payout = serializers.SerializerMethodField()
    pickup = serializers.SerializerMethodField()

    class Meta:
        model = ReturnRequest
        fields = ("id", "kind", "kind_label", "reason", "reason_label", "note", "status", "status_label", "seller_note",
                  "refund_amount", "refund_reference", "created_at", "updated_at", "item", "order_id", "order_code",
                  "customer_name", "seller_name", "payout_method", "payout", "needs_payout", "pickup")
        read_only_fields = fields

    def get_item(self, obj):
        i = obj.order_item
        return {"id": i.id, "name": i.name, "image_url": i.image_url, "quantity": i.quantity, "price": f"{i.price:.2f}", "product": i.product_id}

    def get_payout(self, obj):
        from .refund_flow import mask_payout
        return mask_payout(obj.payout_method, obj.payout_details)

    def get_needs_payout(self, obj):
        """True for a cash-on-delivery refund return that has no UPI/bank details yet (so the customer is asked for them)."""
        return (obj.kind == "refund" and obj.order_item.order.payment_method == "cod" and not obj.payout_details
                and obj.status in ("requested", "approved", "completed"))

    def get_pickup(self, obj):
        """Where the item is on its way back. The pickup code is shown to the customer only: it proves the handover."""
        from delivery.reverse import pickup_summary
        return pickup_summary(obj, with_code=self.context.get("viewer") == "customer")

    def get_seller_name(self, obj):
        s = obj.order_item.seller
        return s.name if s else ""


class SmallPage(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 50


def _qs():
    return ReturnRequest.objects.select_related("order_item__order", "order_item__seller", "user", "pickup", "pickup__partner__user")


class CustomerReturnPayoutView(APIView):
    """The customer says where SmartCart should send a cash-on-delivery refund: POST method=upi|bank and the details."""

    permission_classes = [IsCustomer]

    @transaction.atomic
    def post(self, request, pk):
        from .refund_flow import clean_payout, set_payout_details
        rr = get_object_or_404(lock_rows(ReturnRequest.objects.select_related("order_item__order")), pk=pk, user=request.user)
        if rr.kind != "refund" or rr.order_item.order.payment_method != "cod":
            raise BusinessError("Only cash-on-delivery refunds need payout details. Online payments go back to the original payment method.")
        if rr.status in ("rejected", "cancelled"):
            raise BusinessError("This request is closed.")
        try:
            method, details = clean_payout(request.data)
        except ValueError as exc:
            raise BusinessError(str(exc))
        set_payout_details(rr, method, details)
        return Response({"message": "Thanks. We'll send your refund to this account.", "return": ReturnSerializer(_qs().get(pk=rr.pk), context={"viewer": "customer"}).data})


class CustomerReturnCreateView(APIView):
    permission_classes = [IsCustomer]

    def post(self, request, item_id):
        rr = returns.create_request(request.user, item_id, request.data.get("kind"), request.data.get("reason"), request.data.get("note"))
        record_activity(request.user, UserActivity.Kind.ORDER, "return.requested", f"Asked for a {rr.get_kind_display().lower()}: {rr.order_item.name}", request)
        return Response({"message": "Request sent to the seller.", "return": ReturnSerializer(_qs().get(pk=rr.pk), context={"viewer": "customer"}).data}, status=201)


class CustomerReturnListView(ListAPIView):
    permission_classes = [IsCustomer]
    serializer_class = ReturnSerializer
    pagination_class = SmallPage

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "viewer": "customer"}

    def get_queryset(self):
        return _qs().filter(user=self.request.user)


class CustomerReturnCancelView(APIView):
    permission_classes = [IsCustomer]

    def post(self, request, pk):
        rr = returns.cancel_request(request.user, pk)
        return Response({"message": "Request cancelled.", "return": ReturnSerializer(_qs().get(pk=rr.pk), context={"viewer": "customer"}).data})


class SellerReturnListView(ListAPIView):
    permission_classes = [IsSeller]
    serializer_class = ReturnSerializer
    pagination_class = SmallPage

    def get_queryset(self):
        qs = _qs().filter(order_item__seller=self.request.user)
        status = self.request.query_params.get("status")
        if status == "open":
            qs = qs.filter(status__in=["requested", "approved", "received"])
        elif status in ReturnRequest.Status.values:
            qs = qs.filter(status=status)
        return qs


class SellerReturnActionView(APIView):
    permission_classes = [IsSeller]

    def post(self, request, pk, action):
        rr = returns.apply_action(pk, action, request.data.get("note", ""), seller=request.user)
        return Response({"message": "Updated.", "return": ReturnSerializer(_qs().get(pk=rr.pk)).data})
