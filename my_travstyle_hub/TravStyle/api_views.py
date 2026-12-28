import json
import io
from django.http import FileResponse
from reportlab.lib.pagesizes import A5
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from django.contrib.auth import authenticate, get_user_model
from django.core import signing
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import Booking, MpesaTransaction, Parcel, TripPackage
from .mpesa import normalize_kenyan_phone, trigger_stk_push

User = get_user_model()
TOKEN_SALT = "travstyle-mobile-auth"


def _make_token(user):
    return signing.dumps({"user_id": user.id}, salt=TOKEN_SALT)


def _get_user_from_request(request):
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header.removeprefix("Bearer ").strip()
    try:
        data = signing.loads(token, salt=TOKEN_SALT, max_age=60 * 60 * 24 * 30)  # 30 days
        return User.objects.filter(id=data.get("user_id")).first()
    except signing.BadSignature:
        return None


@csrf_exempt
@require_POST
def api_register(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    username = str(payload.get("username", "")).strip()
    email = str(payload.get("email", "")).strip()
    password = str(payload.get("password", ""))

    if not username or not password:
        return JsonResponse({"error": "Username and password are required."}, status=400)
    if User.objects.filter(username__iexact=username).exists():
        return JsonResponse({"error": "Username is already taken."}, status=409)

    user = User.objects.create_user(username=username, email=email, password=password)
    return JsonResponse(
        {
            "token": _make_token(user),
            "user_id": user.id,
            "username": user.username,
            "email": user.email,
        },
        status=201,
    )


@csrf_exempt
@require_POST
def api_login(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))

    user = authenticate(request, username=username, password=password)
    if not user:
        return JsonResponse({"error": "Invalid username or password."}, status=401)

    return JsonResponse(
        {
            "token": _make_token(user),
            "user_id": user.id,
            "username": user.username,
            "email": user.email,
        }
    )


@csrf_exempt
@require_POST
def api_create_booking(request):
    user = _get_user_from_request(request)
    if not user:
        return JsonResponse({"error": "Authentication required. Please log in."}, status=401)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    trip_id = payload.get("trip_id")
    seats = int(payload.get("seats") or payload.get("seat_number") or 1)
    raw_phone = str(payload.get("phone_number", "")).strip()

    trip = TripPackage.objects.filter(id=trip_id, is_active=True).first()
    if not trip:
        return JsonResponse({"error": "Trip not found."}, status=404)
    if seats < 1 or seats > trip.available_seats:
        return JsonResponse({"error": f"Choose 1 to {trip.available_seats} seats."}, status=400)

    try:
        phone = normalize_kenyan_phone(raw_phone)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    amount = int(trip.price_kes * seats)
    booking = Booking.objects.create(
        user=user,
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
        return JsonResponse({"error": f"Daraja error: {exc}"}, status=502)

    if stk_res.get("ResponseCode") == "0":
        MpesaTransaction.objects.create(
            booking=booking,
            merchant_request_id=stk_res.get("MerchantRequestID", ""),
            checkout_request_id=stk_res["CheckoutRequestID"],
            phone_number=phone,
            amount=booking.total_amount,
        )
        return JsonResponse(
            {
                "reference": booking.reference,
                "status": booking.status,
                "total_amount": booking.total_amount,
                "checkout_request_id": stk_res["CheckoutRequestID"],
                "message": "STK Push sent! Enter your M-Pesa PIN on your phone.",
            },
            status=201,
        )

    booking.status = "FAILED"
    booking.save(update_fields=["status"])
    return JsonResponse(
        {
            "error": stk_res.get("errorMessage")
            or stk_res.get("ResponseDescription")
            or "Failed to initiate M-Pesa payment."
        },
        status=400,
    )
@require_GET
def api_trips(request):
    origin = request.GET.get("origin", "").strip().lower()
    destination = request.GET.get("destination", "").strip().lower()

    qs = TripPackage.objects.filter(is_active=True).order_by("departure_date")
    if origin:
        qs = qs.filter(departure_from__icontains=origin)
    if destination:
        qs = qs.filter(destination__icontains=destination)

    capacity = 14
    data = []
    for t in qs:
        booked = sum(b.seats for b in t.bookings.filter(status="CONFIRMED"))
        available = max(0, t.available_seats)
        data.append(
            {
                "id": t.id,
                "route": f"{t.departure_from} -> {t.destination}",
                "departure_time": t.departure_date.isoformat() if t.departure_date else "",
                "fare_amount": str(t.price_kes),
                "is_dispatched": False,
                "booked_seats_count": booked,
                "available_seats": available,
                "is_full": available == 0,
                "vehicle": {
                    "registration_number": t.title,
                    "vehicle_type": "Shuttle",
                    "capacity": max(capacity, booked + available),
                },
            }
        )

    return JsonResponse(data, safe=False)


@require_GET
def api_parcel_status(request, tracking_number):
    booking = Booking.objects.select_related("trip").filter(reference__iexact=tracking_number).first()
    if not booking:
        return JsonResponse({"error": "Not found"}, status=404)

    return JsonResponse(
        {
            "tracking_number": booking.reference,
            "destination_stage": booking.trip.destination,
            "status": booking.status,
            "fee_amount": str(booking.total_amount),
        }
    )
@require_GET
def api_my_bookings(request):
    user = _get_user_from_request(request)
    if not user:
        return JsonResponse({"error": "Authentication required."}, status=401)

    qs = (
        Booking.objects.select_related("trip")
        .filter(user=user)
        .order_by("-id")
    )
    data = [
        {
            "reference": b.reference,
            "trip_id": b.trip.id,
            "route": f"{b.trip.departure_from} -> {b.trip.destination}",
            "vehicle": b.trip.title,
            "departure_time": b.trip.departure_date.isoformat() if b.trip.departure_date else "",
            "seats": b.seats,
            "total_amount": b.total_amount,
            "payer_phone": b.payer_phone,
            "status": b.status,
        }
        for b in qs
    ]
    return JsonResponse(data, safe=False)
@require_GET
def api_booking_ticket_pdf(request, reference):
    user = _get_user_from_request(request)
    if not user:
        return JsonResponse({"error": "Authentication required."}, status=401)

    try:
        booking = Booking.objects.select_related("trip").get(
            reference=reference,
            user=user,
        )
    except Booking.DoesNotExist:
        return JsonResponse({"error": "Booking not found."}, status=404)

    if booking.status.upper() != "CONFIRMED":
        return JsonResponse(
            {"error": "Ticket is only available for confirmed bookings."},
            status=400,
        )

    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=A5)
    width, height = A5

    # Navy Header Bar
    p.setFillColor(colors.HexColor("#0F172A"))
    p.rect(0, height - 80, width, 80, fill=1, stroke=0)

    # Amber Accent Stripe
    p.setFillColor(colors.HexColor("#F59E0B"))
    p.rect(0, height - 85, width, 5, fill=1, stroke=0)

    # Header Title
    p.setFillColor(colors.white)
    p.setFont("Helvetica-Bold", 20)
    p.drawString(30, height - 45, "TravStyle E-Ticket")
    p.setFont("Helvetica", 11)
    p.drawString(30, height - 65, f"CONFIRMED • Ref: {booking.reference}")

    # Ticket Details
    y = height - 125
    details = [
        ("Passenger", user.username),
        ("Route", f"{booking.trip.departure_from} -> {booking.trip.destination}"),
        ("Vehicle", booking.trip.title),
        (
            "Departure",
            booking.trip.departure_date.strftime("%Y-%m-%d %H:%M")
            if booking.trip.departure_date
            else "TBD",
        ),
        ("Seats", str(booking.seats)),
        ("Amount Paid", f"KES {booking.total_amount}"),
        ("M-Pesa Phone", booking.payer_phone),
        ("Status", booking.status),
    ]

    for label, value in details:
        p.setFillColor(colors.HexColor("#64748B"))
        p.setFont("Helvetica", 10)
        p.drawString(30, y, label)

        p.setFillColor(colors.HexColor("#0F172A"))
        p.setFont("Helvetica-Bold", 11)
        p.drawString(150, y, str(value))
        y -= 26

    # Footer
    p.setStrokeColor(colors.HexColor("#E2E8F0"))
    p.line(30, y - 10, width - 30, y - 10)
    p.setFillColor(colors.HexColor("#059669"))
    p.setFont("Helvetica-Bold", 10)
    p.drawString(30, y - 32, "Present this ticket at the boarding stage.")

    p.showPage()
    p.save()
    buffer.seek(0)

    return FileResponse(
        buffer,
        as_attachment=True,
        filename=f"TravStyle_Ticket_{booking.reference}.pdf",
        content_type="application/pdf",
    )
@require_GET
def api_parcel_status(request, tracking_number):
    try:
        parcel = Parcel.objects.get(tracking_number__iexact=tracking_number.strip())
    except Parcel.DoesNotExist:
        return JsonResponse({"error": "Waybill not found."}, status=404)

    return JsonResponse({
        "tracking_number": parcel.tracking_number,
        "destination_stage": parcel.destination_stage,
        "status": parcel.status,
        "fee_amount": str(parcel.fee_amount),
    })