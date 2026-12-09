from django.urls import path
from rest_framework.routers import SimpleRouter

from . import invoice, notifications, return_views, review_views, seller_views, shipping_docs, stock_alerts, views
from .jobs import RunJobsView

router = SimpleRouter()
router.register("seller/coupons", views.CouponManagementViewSet, basename="seller-coupons")

urlpatterns = [
    path("cart/", views.CartView.as_view()),
    path("cart/items/", views.CartItemAddView.as_view()),
    path("cart/items/<int:pk>/", views.CartItemDetailView.as_view()),
    path("wishlist/", views.WishlistView.as_view()),
    path("wishlist/<int:product_id>/", views.WishlistDetailView.as_view()),
    path("orders/", views.OrderListCreateView.as_view()),
    path("orders/<int:pk>/", views.OrderDetailView.as_view()),
    path("orders/<int:pk>/cancel/", views.CustomerOrderCancelView.as_view()),
    path("orders/<int:pk>/invoice/", invoice.InvoiceView.as_view()),
    path("orders/items/<int:item_id>/return/", return_views.CustomerReturnCreateView.as_view()),
    path("returns/", return_views.CustomerReturnListView.as_view()),
    path("returns/<int:pk>/cancel/", return_views.CustomerReturnCancelView.as_view()),
    path("returns/<int:pk>/payout/", return_views.CustomerReturnPayoutView.as_view()),
    path("seller/documents/packing-slips/", shipping_docs.PackingSlipView.as_view()),
    path("seller/documents/labels/", shipping_docs.ShippingLabelView.as_view()),
    path("seller/returns/", return_views.SellerReturnListView.as_view()),
    path("seller/returns/<int:pk>/<str:action>/", return_views.SellerReturnActionView.as_view()),
    path("notifications/", notifications.NotificationListView.as_view()),
    path("notifications/read/", notifications.NotificationReadView.as_view()),
    path("inbox/", notifications.InboxListView.as_view()),
    path("inbox/read/", notifications.InboxReadView.as_view()),
    path("products/<int:product_id>/notify-me/", stock_alerts.StockAlertView.as_view()),
    path("products/<int:product_id>/reviews/", review_views.ReviewListView.as_view()),
    path("products/<int:product_id>/reviews/mine/", review_views.MyReviewView.as_view()),
    path("coupons/apply/", views.CouponApplyView.as_view()),
    path("shipping-addresses/", views.ShippingAddressListCreateView.as_view()),
    path("shipping-addresses/<int:pk>/", views.ShippingAddressDetailView.as_view()),
    path("internal/run-jobs/", RunJobsView.as_view()),
    path("payments/razorpay/webhook/", views.RazorpayWebhookView.as_view()),
    path("payments/razorpay/<int:order_id>/create/", views.RazorpayCreateView.as_view()),
    path("payments/razorpay/<int:order_id>/verify/", views.RazorpayVerifyView.as_view()),
    path("payments/razorpay/<int:order_id>/failure/", views.RazorpayFailureView.as_view()),
    path("payments/razorpay/<int:order_id>/qr/", views.RazorpayQRCreateView.as_view()),
    path("payments/razorpay/<int:order_id>/qr/status/", views.RazorpayQRStatusView.as_view()),
    path("seller/notifications/", views.SellerNotificationsView.as_view()),
    path("seller/notifications/<int:pk>/read/", views.SellerNotificationReadView.as_view()),
    path("seller/push-subscription/", views.PushSubscriptionView.as_view()),
    path("seller/profile/", seller_views.SellerProfileView.as_view()),
    path("seller/stats/", seller_views.SellerStatsView.as_view()),
    path("seller/orders/", seller_views.SellerOrderListView.as_view()),
    path("seller/orders/<int:pk>/", seller_views.SellerOrderUpdateView.as_view()),
] + router.urls
