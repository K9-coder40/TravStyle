import uuid
from django.conf import settings
from django.db import models


class TripPackage(models.Model):
    title = models.CharField(max_length=150)
    departure_from = models.CharField(max_length=100)
    destination = models.CharField(max_length=100)
    departure_date = models.DateTimeField()
    price_kes = models.PositiveIntegerField()
    available_seats = models.PositiveIntegerField(default=14)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.title} ({self.destination})"


class Booking(models.Model):
    STATUS_CHOICES = [
        ("PENDING", "Pending Payment"),
        ("CONFIRMED", "Confirmed"),
        ("FAILED", "Payment Failed"),
        ("CANCELLED", "Cancelled"),
    ]

    reference = models.CharField(max_length=12, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bookings"
    )
    trip = models.ForeignKey(
        TripPackage, on_delete=models.PROTECT, related_name="bookings"
    )
    seats = models.PositiveIntegerField(default=1)
    total_amount = models.PositiveIntegerField()
    payer_phone = models.CharField(max_length=15)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="PENDING")
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"TRV-{uuid.uuid4().hex[:6].upper()}"
        if self.trip_id and not self.total_amount:
            self.total_amount = self.trip.price_kes * self.seats
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.reference} - {self.user.username} ({self.status})"


class MpesaTransaction(models.Model):
    booking = models.ForeignKey(
        Booking, on_delete=models.CASCADE, related_name="transactions"
    )
    merchant_request_id = models.CharField(max_length=100, blank=True)
    checkout_request_id = models.CharField(max_length=100, unique=True)
    phone_number = models.CharField(max_length=15)
    amount = models.PositiveIntegerField()
    mpesa_receipt_number = models.CharField(max_length=50, blank=True, null=True)
    result_code = models.IntegerField(blank=True, null=True)
    result_desc = models.CharField(max_length=255, blank=True)
    raw_callback = models.JSONField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.checkout_request_id} ({self.mpesa_receipt_number or 'Pending'})"
    
class Parcel(models.Model):
    STATUS_CHOICES = [
        ("RECEIVED", "Received at Stage"),
        ("IN_TRANSIT", "In Transit"),
        ("ARRIVED", "Arrived at Destination"),
        ("DELIVERED", "Delivered"),
    ]

    tracking_number = models.CharField(max_length=20, unique=True)
    sender_name = models.CharField(max_length=120, blank=True)
    receiver_name = models.CharField(max_length=120, blank=True)
    receiver_phone = models.CharField(max_length=20, blank=True)
    destination_stage = models.CharField(max_length=120)
    fee_amount = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="RECEIVED")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.tracking_number} -> {self.destination_stage} ({self.status})"