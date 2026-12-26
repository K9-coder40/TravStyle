import json
from django.contrib.auth import authenticate, get_user_model
from django.core import signing
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import Booking, MpesaTransaction, TripPackage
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