from django.urls import path

from . import partner_views, views

urlpatterns = [
    # customer / public
    path("pincode/check/", views.PincodeCheckView.as_view()),
    path("orders/<int:pk>/tracking/", views.OrderTrackingView.as_view()),
    # delivery partner
    path("delivery/me/", views.PartnerMeView.as_view()),
    path("delivery/shipments/", views.PartnerShipmentListView.as_view()),
    path("delivery/shipments/<int:pk>/", views.PartnerShipmentDetailView.as_view()),
    path("delivery/apply/", partner_views.PartnerApplyView.as_view()),
    path("orders/shipments/<int:pk>/confirm-courier/", views.CustomerCourierConfirmView.as_view()),
    path("orders/shipments/<int:pk>/dispute-courier/", views.CustomerCourierDisputeView.as_view()),
    path("admin/delivery/shipments/<int:pk>/resolve-courier/", views.AdminCourierResolveView.as_view()),
    path("admin/delivery/partners/<int:pk>/payouts/", views.AdminPartnerPayoutView.as_view()),
    path("delivery/me/area/", views.PartnerAreaView.as_view()),
    path("admin/delivery/shipments/<int:pk>/courier/", views.AdminCourierView.as_view()),
    path("admin/delivery/shipments/<int:pk>/courier-delivered/", views.AdminCourierDeliveredView.as_view()),
    path("admin/delivery/shipments/<int:pk>/courier-claim/", views.AdminCourierClaimView.as_view()),
    path("admin/delivery/shipments/<int:pk>/courier-payment/", views.AdminCourierPaymentView.as_view()),
    path("admin/delivery/shipments/<int:pk>/cod-received/", views.AdminCodRemitView.as_view()),
    path("admin/delivery/shipments/<int:pk>/auto-assign/", views.AdminAutoAssignView.as_view()),
    path("admin/delivery/upload-proof/", views.AdminProofUploadView.as_view()),
    path("admin/delivery/economics/", views.AdminDeliveryEconomicsView.as_view()),
    path("delivery/stats/", partner_views.PartnerStatsView.as_view()),
    path("delivery/history/", partner_views.PartnerHistoryView.as_view()),
    path("delivery/shipments/<int:pk>/route/", partner_views.PartnerRouteView.as_view()),
    path("delivery/shipments/<int:pk>/start/", views.PartnerStartView.as_view()),
    path("delivery/shipments/<int:pk>/ping/", views.PartnerPingView.as_view()),
    path("delivery/shipments/<int:pk>/deliver/", views.PartnerDeliverView.as_view()),
    path("delivery/shipments/<int:pk>/failed/", views.PartnerFailedView.as_view()),
    path("admin/delivery/shipments/<int:pk>/retry/", views.AdminRetryDeliveryView.as_view()),
    path("admin/delivery/shipments/<int:pk>/return/", views.AdminReturnView.as_view()),
    path("admin/delivery/shipments/<int:pk>/return-received/", views.AdminReturnReceivedView.as_view()),
    path("seller/shipments/<int:pk>/return-received/", views.SellerReturnReceivedView.as_view()),
    # seller
    path("seller/pickup/", views.SellerPickupView.as_view()),
    path("seller/shipments/", views.SellerShipmentListView.as_view()),
    # admin
    path("admin/delivery/partners/", views.AdminPartnerListCreateView.as_view()),
    path("admin/delivery/partners/<int:pk>/", views.AdminPartnerDetailView.as_view()),
    path("admin/delivery/shipments/", views.AdminShipmentListView.as_view()),
    path("admin/delivery/shipments/<int:pk>/assign/", views.AdminAssignView.as_view()),
    path("admin/delivery/shipments/<int:pk>/reset-otp/", views.AdminResetOtpView.as_view()),
    path("admin/delivery/live/", views.AdminLiveView.as_view()),
]
