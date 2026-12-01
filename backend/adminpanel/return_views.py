"""Admin: every return request, with the same actions a seller has."""
from django.db.models import Q
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from shop import returns
from shop.models import ReturnRequest
from shop.return_views import ReturnSerializer, _qs
from users.audit import log_action

from .permissions import IsAnyAdmin, IsSuperAdmin
from .views import AdminPagination


class AdminReturnListView(ListAPIView):
    permission_classes = [IsAnyAdmin]
    serializer_class = ReturnSerializer
    pagination_class = AdminPagination

    def get_queryset(self):
        qs = _qs()
        p = self.request.query_params
        if p.get("status") == "open":
            qs = qs.filter(status__in=["requested", "approved", "received"])
        elif p.get("status") in ReturnRequest.Status.values:
            qs = qs.filter(status=p["status"])
        if q := (p.get("q") or "").strip():
            qs = qs.filter(Q(order_item__name__icontains=q) | Q(user__email__icontains=q) | Q(user__name__icontains=q)
                           | Q(order_item__seller__name__icontains=q))
        return qs


class AdminReturnActionView(APIView):
    permission_classes = [IsSuperAdmin]

    def post(self, request, pk, action):
        rr = returns.apply_action(pk, action, request.data.get("note", ""))
        log_action(request, f"return.{action}", rr, order=rr.order_item.order_id, status=rr.status)
        return Response({"message": "Updated.", "return": ReturnSerializer(_qs().get(pk=rr.pk)).data})
