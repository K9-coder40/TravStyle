import json

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import AuthenticationForm
from django.db import models, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .forms import RegisterForm, TripPackageForm
from .models import Booking, MpesaTransaction, TripPackage
from .mpesa import normalize_kenyan_phone, trigger_stk_push


def _style_form(form):
    for field in form.fields.values():
        widget_type = field.widget.__class__.__name__
        existing = field.widget.attrs.get("class", "")
        if widget_type == "CheckboxInput":
            if "form-check-input" not in existing:
                field.widget.attrs["class"] = f"{existing} form-check-input".strip()
        else:
            if "form-control" not in existing:
                field.widget.attrs["class"] = f"{existing} form-control".strip()
    return form


def _is_staff(user):
    return user.is_staff


# --- Public & Auth Views ---

def home(request):
    trips = TripPackage.objects.filter(is_active=True).order_by("departure_date")
    return render(request, "home.html", {"trips": trips})


def register_user(request):
    if request.user.is_authenticated:
        return redirect("user_dashboard")
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Account created! Please log in.")
            return redirect("login")
    else:
        form = RegisterForm()
    return render(request, "authentication.html", {"form": _style_form(form), "mode": "register"})


def login_user(request):
    if request.user.is_authenticated:
        return redirect("admin_dashboard" if request.user.is_staff else "user_dashboard")
    if request.method == "POST":
        form = AuthenticationForm(request, data=request.POST)
        _style_form(form)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            if user.is_staff:
                return redirect("admin_dashboard")
            return redirect("user_dashboard")
    else:
        form = _style_form(AuthenticationForm(request))
    return render(request, "authentication.html", {"form": form, "mode": "login"})


@require_POST
def logout_user(request):
    logout(request)
    return redirect("login")


# --- User Dashboard & Booking / M-Pesa Flow ---

@login_required(login_url="login")
def user_dashboard(request):
    trips = TripPackage.objects.filter(is_active=True).order_by("departure_date")
    bookings = (
        Booking.objects.filter(user=request.user)
        .select_related("trip")
        .order_by("-created_at")
    )
    return render(
        request,
        "bookings.html",
        {"trips": trips, "bookings": bookings},
    )


def trip_detail(request, trip_id):
    trip = get_object_or_404(TripPackage, id=trip_id, is_active=True)
    return render(request, "mpesa_trip_details.html", {"trip": trip})


@login_required(login_url="login")
@require_POST
def initiate_mpesa_booking(request, trip_id):
    trip = get_object_or_404(TripPackage, id=trip_id, is_active=True)
    raw_amount = request.POST.get("amount", "").strip()
    raw_phone = request.POST.get("phone_number", "")
    raw_seats = request.POST.get("seats", "1")

    try:
        seats = int(raw_seats)
        if seats < 1 or seats > trip.available_seats:
            raise ValueError("Choose a valid number of seats within available seats.")
        phone = normalize_kenyan_phone(raw_phone)

        if raw_amount:
            amount = int(float(raw_amount))
        else:
            amount = int(trip.price_kes * seats)

        if amount < 1:
            raise ValueError("Enter a valid amount of at least KES 1.")
    except ValueError as exc:
        return render(
            request,
            "mpesa_trip_details.html",
            {
                "trip": trip,
                "error": str(exc),
                "entered_amount": raw_amount,
                "entered_phone": raw_phone,
                "entered_seats": raw_seats,
            },
        )

    booking = Booking.objects.create(
        user=request.user,
        trip=trip,
        seats=seats,
        total_amount=amount,
        payer_phone=phone,
        status="PENDING",
    )

    try:
        stk_res = trigger_stk_push(
            phone_number=phone,
            amount=booking.total_amount,
            account_reference="TravStyle",
            desc=f"TravStyle {booking.reference}",
        )
    except Exception as exc:
        booking.status = "FAILED"
        booking.save(update_fields=["status"])
        return render(
            request,
            "mpesa_trip_details.html",
            {
                "trip": trip,
                "error": f"Daraja request error: {exc}",
                "entered_amount": amount,
                "entered_phone": phone,
                "entered_seats": seats,
            },
        )

    if stk_res.get("ResponseCode") == "0":
        MpesaTransaction.objects.create(
            booking=booking,
            merchant_request_id=stk_res.get("MerchantRequestID", ""),
            checkout_request_id=stk_res["CheckoutRequestID"],
            phone_number=phone,
            amount=booking.total_amount,
        )
        messages.info(request, "STK Push sent! Enter your M-Pesa PIN on your phone.")
        return redirect("booking_status", reference=booking.reference)

    booking.status = "FAILED"
    booking.save(update_fields=["status"])
    return render(
        request,
        "mpesa_trip_details.html",
        {
            "trip": trip,
            "error": stk_res.get("errorMessage")
            or stk_res.get("ResponseDescription")
            or "Failed to initiate M-Pesa payment.",
            "entered_amount": amount,
            "entered_phone": phone,
            "entered_seats": seats,
        },
    )


@login_required(login_url="login")
def booking_status(request, reference):
    if request.user.is_staff:
        booking = get_object_or_404(
            Booking.objects.select_related("trip", "user"), reference=reference
        )
    else:
        booking = get_object_or_404(
            Booking.objects.select_related("trip", "user"),
            reference=reference,
            user=request.user,
        )
    latest_tx = booking.transactions.order_by("-created_at").first()
    return render(
        request,
        "bookings_status.html",
        {"booking": booking, "latest_tx": latest_tx},
    )


@login_required(login_url="login")
@require_POST
def cancel_booking(request, reference):
    booking = get_object_or_404(Booking, reference=reference, user=request.user)
    if booking.status == "PENDING":
        booking.status = "CANCELLED"
        booking.save(update_fields=["status"])
        messages.info(request, f"Booking {booking.reference} cancelled.")
    return redirect("user_dashboard")


@csrf_exempt
@require_POST
def mpesa_callback(request):
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Invalid JSON"}, status=400)

    stk = data.get("Body", {}).get("stkCallback", {})
    checkout_id = stk.get("CheckoutRequestID")
    result_code = stk.get("ResultCode")
    result_desc = stk.get("ResultDesc", "")

    if not checkout_id:
        return JsonResponse({"ResultCode": 0, "ResultDesc": "Ignored"})

    with transaction.atomic():
        tx = (
            MpesaTransaction.objects.select_for_update()
            .select_related("booking", "booking__trip")
            .filter(checkout_request_id=checkout_id)
            .first()
        )
        if not tx:
            return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})

        if tx.booking.status == "CONFIRMED":
            return JsonResponse({"ResultCode": 0, "ResultDesc": "Already confirmed"})

        tx.result_code = result_code
        tx.result_desc = result_desc
        tx.raw_callback = data

        if result_code == 0:
            items = stk.get("CallbackMetadata", {}).get("Item", [])
            meta = {i.get("Name"): i.get("Value") for i in items if i.get("Name")}
            tx.mpesa_receipt_number = meta.get("MpesaReceiptNumber")
            tx.save()

            booking = tx.booking
            booking.status = "CONFIRMED"
            booking.save(update_fields=["status"])

            trip = booking.trip
            trip.available_seats = max(0, trip.available_seats - booking.seats)
            trip.save(update_fields=["available_seats"])
        else:
            tx.save()
            tx.booking.status = "FAILED"
            tx.booking.save(update_fields=["status"])

    return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})


# --- Staff / Admin CRUD Views ---

@login_required(login_url="login")
@user_passes_test(_is_staff, login_url="login")
def admin_dashboard(request):
    trips = TripPackage.objects.order_by("departure_date")
    recent_bookings = Booking.objects.select_related("user", "trip").order_by("-created_at")[:15]
    total_bookings = Booking.objects.count()
    confirmed_revenue = (
        Booking.objects.filter(status="CONFIRMED").aggregate(
            total=models.Sum("total_amount")
        )["total"]
        or 0
    )
    return render(
        request,
        "admin_dashboard.html",
        {
            "trips": trips,
            "recent_bookings": recent_bookings,
            "total_bookings": total_bookings,
            "confirmed_revenue": confirmed_revenue,
        },
    )


@login_required(login_url="login")
@user_passes_test(_is_staff, login_url="login")
def add_trip(request):
    if request.method == "POST":
        form = TripPackageForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Trip / vehicle package added.")
            return redirect("admin_dashboard")
    else:
        form = TripPackageForm()
    return render(request, "trip_form.html", {"form": _style_form(form), "mode": "create"})


@login_required(login_url="login")
@user_passes_test(_is_staff, login_url="login")
def update_trip(request, trip_id):
    trip = get_object_or_404(TripPackage, id=trip_id)
    if request.method == "POST":
        form = TripPackageForm(request.POST, request.FILES, instance=trip)
        if form.is_valid():
            form.save()
            messages.success(request, "Trip / vehicle package updated.")
            return redirect("admin_dashboard")
    else:
        form = TripPackageForm(instance=trip)
    return render(request, "trip_form.html", {"form": _style_form(form), "mode": "edit", "trip": trip})


@login_required(login_url="login")
@user_passes_test(_is_staff, login_url="login")
@require_POST
def delete_trip(request, trip_id):
    trip = get_object_or_404(TripPackage, id=trip_id)
    trip.delete()
    messages.success(request, "Trip / vehicle package deleted.")
    return redirect("admin_dashboard")