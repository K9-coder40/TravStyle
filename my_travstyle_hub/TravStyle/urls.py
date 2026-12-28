from django.urls import path
from . import views
from . import api_views

urlpatterns = [
    # Public & Auth
    path("", views.home, name="home"),
    path("register/", views.register_user, name="register"),
    path("login/", views.login_user, name="login"),
    path("logout/", views.logout_user, name="logout"),

    # User Dashboard & Bookings
    path("bookings/", views.user_dashboard, name="my_bookings"),
    path("user/dashboard/", views.user_dashboard, name="user_dashboard"),

    # Trips, Booking & M-Pesa STK Push
    path("trips/<int:trip_id>/", views.trip_detail, name="trip_detail"),
    path("trips/<int:trip_id>/pay/", views.initiate_mpesa_booking, name="initiate_mpesa_booking"),
    path("bookings/<str:reference>/status/", views.booking_status, name="booking_status"),
    path("bookings/<str:reference>/cancel/", views.cancel_booking, name="cancel_booking"),

    # Safaricom Daraja Callback (server-to-server webhook)
    path("mpesa/callback/", views.mpesa_callback, name="mpesa_callback"),

    # Staff / Admin Dashboard & Trip/Vehicle CRUD
    path("dashboard/", views.admin_dashboard, name="admin_dashboard"),
    path("dashboard/trips/add/", views.add_trip, name="trip_create"),
    path("dashboard/trips/<int:trip_id>/edit/", views.update_trip, name="trip_edit"),
    path("dashboard/trips/<int:trip_id>/delete/", views.delete_trip, name="trip_delete"),
    #api_views
    path("api/trips/", api_views.api_trips, name="api_trips"),
    path("api/bookings/", api_views.api_create_booking, name="api_create_booking"),
    path("api/parcels/<str:tracking_number>/", api_views.api_parcel_status, name="api_parcel_status"),
    #Authentication API endpoints
    path("api/auth/register/", api_views.api_register, name="api_register"),
    path("api/auth/login/", api_views.api_login, name="api_login"),
    path("api/bookings/mine/", api_views.api_my_bookings, name="api_my_bookings"),
    path("api/bookings/<str:reference>/ticket/", api_views.api_booking_ticket_pdf, name="api_booking_ticket_pdf"),
    path("api/parcels/<str:tracking_number>/", api_views.api_parcel_status, name="api_parcel_status"),

]