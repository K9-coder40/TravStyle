import json
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import Booking, TripPackage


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
        booked = sum(
            b.seats for b in t.bookings.filter(status="CONFIRMED")
        )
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


@csrf_exempt
@require_POST
def api_create_booking(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    trip_id = payload.get("trip_id")
    seats = int(payload.get("seat_number") or payload.get("seats") or 1)
    phone = str(payload.get("phone_number", "")).strip()
    passenger_name = str(payload.get("passenger_name", "")).strip()

    if not trip_id or not phone or seats < 1:
        return JsonResponse({"error": "trip_id, phone_number, and valid seat are required"}, status=400)

    trip = TripPackage.objects.filter(id=trip_id, is_active=True).first()
    if not trip:
        return JsonResponse({"error": "Trip not found"}, status=404)

    return JsonResponse(
        {
            "status": "PENDING",
            "trip_id": trip.id,
            "passenger_name": passenger_name,
            "phone_number": phone,
            "seat_number": seats,
            "total_amount": trip.price_kes * seats,
            "message": "Booking request received. Complete M-Pesa payment on web/STK flow.",
        },
        status=201,
    )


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