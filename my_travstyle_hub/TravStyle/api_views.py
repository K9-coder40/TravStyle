from django.http import JsonResponse
from django.views.decorators.http import require_GET
from .models import Trip  # adjust model name if different

@require_GET
def api_trips(request):
    origin = request.GET.get("origin", "").strip().lower()
    destination = request.GET.get("destination", "").strip().lower()

    qs = Trip.objects.select_related("vehicle").all()
    if origin:
        qs = qs.filter(route__icontains=origin)
    if destination:
        qs = qs.filter(route__icontains=destination)

    data = [
        {
            "id": t.id,
            "route": t.route,
            "departure_time": t.departure_time.isoformat() if t.departure_time else "",
            "fare_amount": str(t.fare_amount),
            "is_dispatched": getattr(t, "is_dispatched", False),
            "booked_seats_count": getattr(t, "booked_seats_count", 0),
            "available_seats": getattr(t, "available_seats", 0),
            "is_full": getattr(t, "is_full", False),
            "vehicle": {
                "registration_number": t.vehicle.registration_number if t.vehicle else "",
                "vehicle_type": getattr(t.vehicle, "vehicle_type", "Shuttle") if t.vehicle else "Shuttle",
                "capacity": t.vehicle.capacity if t.vehicle else 14,
            },
        }
        for t in qs
    ]
    return JsonResponse(data, safe=False)