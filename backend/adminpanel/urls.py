from django.urls import path

from . import analytics_views, catalog_views, finance_views, marketing_views, order_views, payments_views, return_views, review_views, seller_finance_views, staff_views, support_views, views

urlpatterns = [
    # dashboard, users, sellers, audit log
    path("admin/dashboard/", views.AdminDashboardView.as_view()),
    path("admin/analytics/", analytics_views.AdminAnalyticsView.as_view()),
    path("admin/users/", views.AdminUserListView.as_view()),
    path("admin/users/<int:pk>/status/", views.AdminUserStatusView.as_view()),
    path("admin/sellers/", views.AdminSellerListView.as_view()),
    path("admin/sellers/<int:pk>/", views.AdminSellerDetailView.as_view()),
    path("admin/audit-log/", views.AdminAuditLogView.as_view()),
    # products and categories
    path("admin/products/", catalog_views.AdminProductListView.as_view()),
    path("admin/products/bulk/", catalog_views.AdminProductBulkView.as_view()),
    path("admin/products/<int:pk>/moderate/", catalog_views.AdminProductModerateView.as_view()),
    path("admin/products/<int:pk>/", catalog_views.AdminProductDeleteView.as_view()),
    path("admin/categories/", catalog_views.AdminCategoryListCreateView.as_view()),
    path("admin/categories/<int:pk>/", catalog_views.AdminCategoryDetailView.as_view()),
    path("seller/earnings/", seller_finance_views.SellerEarningsView.as_view()),
    path("seller/earnings/items/", seller_finance_views.SellerEarningsItemsView.as_view()),
    path("seller/earnings/export/", seller_finance_views.SellerEarningsExportView.as_view()),
    path("seller/payouts/", seller_finance_views.SellerPayoutListView.as_view()),
    path("admin/returns/", return_views.AdminReturnListView.as_view()),
    path("admin/returns/<int:pk>/<str:action>/", return_views.AdminReturnActionView.as_view()),
    # reviews and delivery areas
    path("admin/reviews/", review_views.AdminReviewListView.as_view()),
    path("admin/reviews/<int:pk>/moderate/", review_views.AdminReviewModerateView.as_view()),
    path("admin/reviews/<int:pk>/", review_views.AdminReviewDeleteView.as_view()),
    path("admin/service-areas/", review_views.AdminServiceAreaListView.as_view()),
    path("admin/service-areas/add/", review_views.AdminServiceAreaCreateView.as_view()),
    path("admin/service-areas/<int:pk>/", review_views.AdminServiceAreaDetailView.as_view()),
    # orders and payments
    path("admin/orders/", order_views.AdminOrderListView.as_view()),
    path("admin/orders/<int:pk>/", order_views.AdminOrderDetailView.as_view()),
    path("admin/orders/<int:pk>/cancel/", order_views.AdminOrderCancelView.as_view()),
    path("admin/orders/<int:pk>/items/<int:item_id>/status/", order_views.AdminOrderItemStatusView.as_view()),
    path("admin/payments/", order_views.AdminPaymentListView.as_view()),
    # finance and reports
    path("admin/finance/", finance_views.AdminLedgerView.as_view()),
    path("admin/finance/payouts/", finance_views.AdminPayoutView.as_view()),
    path("admin/reports/<str:name>/", finance_views.AdminReportView.as_view()),
    # promotions and settings
    path("admin/coupons/", marketing_views.AdminCouponListCreateView.as_view()),
    path("admin/coupons/<int:pk>/", marketing_views.AdminCouponDetailView.as_view()),
    path("admin/banners/", marketing_views.AdminBannerListCreateView.as_view()),
    path("admin/banners/<int:pk>/", marketing_views.AdminBannerDetailView.as_view()),
    path("admin/settings/", marketing_views.AdminSettingsView.as_view()),
    # support (admin side)
    path("admin/tickets/", support_views.AdminTicketListView.as_view()),
    path("admin/tickets/<int:pk>/", support_views.AdminTicketDetailView.as_view()),
    path("admin/tickets/<int:pk>/reply/", support_views.AdminTicketReplyView.as_view()),
    # payments health, refunds that need a person
    path("admin/payments/health/", payments_views.PaymentsHealthView.as_view()),
    path("admin/payments/refunds/", payments_views.RefundListView.as_view()),
    path("admin/payments/refunds/<int:pk>/approve/", payments_views.RefundApproveView.as_view()),
    path("admin/payments/refunds/<int:pk>/retry/", payments_views.RefundRetryView.as_view()),
    path("admin/payments/refunds/<int:pk>/mark-done/", payments_views.RefundMarkDoneView.as_view()),
    # staff
    path("admin/me/", staff_views.AdminMeView.as_view()),
    path("admin/staff/", staff_views.AdminStaffListCreateView.as_view()),
    path("admin/staff/<int:pk>/", staff_views.AdminStaffDetailView.as_view()),
    # public + customer/seller facing
    path("banners/", marketing_views.PublicBannerListView.as_view()),
    path("store-settings/", marketing_views.PublicStoreSettingsView.as_view()),
    path("support/tickets/", support_views.TicketListCreateView.as_view()),
    path("support/tickets/<int:pk>/", support_views.TicketDetailView.as_view()),
    path("support/tickets/<int:pk>/messages/", support_views.TicketReplyView.as_view()),
]
