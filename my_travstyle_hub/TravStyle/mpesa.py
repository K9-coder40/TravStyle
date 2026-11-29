import base64
from datetime import datetime
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings

from my_travstyle_hub.TravStyle.models import Booking


def normalize_kenyan_phone(raw_phone: str) -> str:
    digits = re.sub(r"\D", "", raw_phone or "")
    if digits.startswith("254") and len(digits) == 12:
        return digits
    if digits.startswith("0") and len(digits) == 10:
        return "254" + digits[1:]
    if len(digits) == 9 and digits[0] in ("7", "1"):
        return "254" + digits
    raise ValueError("Enter a valid Kenyan phone number (e.g. 0712345678 or 254712345678).")


def get_mpesa_access_token() -> str:
    base_url = getattr(settings, "MPESA_BASE_URL", "https://sandbox.safaricom.co.ke").rstrip("/")
    url = f"{base_url}/oauth/v1/generate?grant_type=client_credentials"
    credentials = f"{settings.MPESA_CONSUMER_KEY}:{settings.MPESA_CONSUMER_SECRET}"
    authorization = base64.b64encode(credentials.encode("utf-8")).decode("utf-8")
    request = Request(url, headers={"Authorization": f"Basic {authorization}"})

    with urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))["access_token"]


def trigger_stk_push(phone_number: str, amount: int, account_reference: str, desc: str) -> dict:
    base_url = getattr(settings, "MPESA_BASE_URL", "https://sandbox.safaricom.co.ke").rstrip("/")
    token = get_mpesa_access_token()
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    raw_password = f"{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{timestamp}"
    password = base64.b64encode(raw_password.encode("utf-8")).decode("utf-8")

    payload = {
        "BusinessShortCode": settings.MPESA_SHORTCODE,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": int(amount),
        "PartyA": phone_number,
        "PartyB": settings.MPESA_SHORTCODE,
        "PhoneNumber": phone_number,
        "CallBackURL": settings.MPESA_CALLBACK_URL,
        "AccountReference": "TravStyle",
        "TransactionDesc": f"TravStyle {Booking.reference}",
    }
    request = Request(
        f"{base_url}/mpesa/stkpush/v1/processrequest",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        return json.loads(error.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {"ResponseDescription": body or f"HTTP {error.code}"}