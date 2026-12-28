from django.contrib import admin
from .models import Parcel, TripPackage, Booking, MpesaTransaction
# Register your models here.
admin.site.register(TripPackage)
admin.site.register(Booking)
admin.site.register(MpesaTransaction)
admin.site.register(Parcel)