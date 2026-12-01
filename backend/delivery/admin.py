from django.contrib import admin

from .models import DeliveryPartner, LocationPing, Shipment

admin.site.register(DeliveryPartner)
admin.site.register(Shipment)
admin.site.register(LocationPing)
