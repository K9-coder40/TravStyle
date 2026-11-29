from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from .models import TripPackage


class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=False)

    class Meta:
        model = User
        fields = ["username", "email"]


class TripPackageForm(forms.ModelForm):
    class Meta:
        model = TripPackage
        fields = [
            "title",
            "departure_from",
            "destination",
            "departure_date",
            "price_kes",
            "available_seats",
            "description",
            "is_active",
        ]
        labels = {
            "departure_from":"From (Start)",
            "destination":"To (Destination)",
            "price_kes":"Price (KES)",
        }
        widgets = {
            "departure_from": forms.TelInput(attrs={"placeholder":"e.g. Nakuru or Kericho"}),
            "destination": forms.TelInput(attrs={"placeholder":"e.g. Nairobi or Kisumu"}),
            "departure_date": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }