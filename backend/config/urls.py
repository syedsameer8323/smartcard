from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/", include("users.urls")),
    path("api/", include("catalog.urls")),
    path("api/", include("shop.urls")),
    path("api/", include("assistant.urls")),  # AI Shopping Assistant
    path("api/", include("delivery.urls")),  # Delivery + live tracking
    path("api/", include("adminpanel.urls")),  # Admin panel APIs
]
