"""PIN code serviceability and delivery-date estimates (shared by product page, checkout and order creation)."""
import re
from datetime import timedelta

from django.utils import timezone

from .models import ServiceablePincode

PIN_RE = re.compile(r"^[1-9][0-9]{5}$")
DEFAULT_MIN_DAYS = 3
DEFAULT_MAX_DAYS = 5
# Sellers need a day to pack before the courier clock starts.
HANDLING_DAYS = 1


def is_valid_pin(pin):
    return bool(PIN_RE.match(str(pin or "").strip()))


def check_pincode(pin):
    """Return a dict describing whether we deliver to `pin` and when it should arrive.

    Keys: pincode, valid, serviceable, cod_available, city, state, min_days, max_days,
    earliest (date), latest (date), message.
    """
    pin = str(pin or "").strip()
    if not is_valid_pin(pin):
        return {"pincode": pin, "valid": False, "serviceable": False, "cod_available": False, "city": "", "state": "",
                "min_days": None, "max_days": None, "earliest": None, "latest": None,
                "message": "Enter a valid 6-digit PIN code."}

    areas = ServiceablePincode.objects.filter(is_active=True)
    if areas.exists():
        area = areas.filter(pincode=pin).first()
        if area is None:
            return {"pincode": pin, "valid": True, "serviceable": False, "cod_available": False, "city": "", "state": "",
                    "min_days": None, "max_days": None, "earliest": None, "latest": None,
                    "message": f"Sorry, we don't deliver to {pin} yet."}
        lo, hi, cod, city, state = area.min_days, max(area.max_days, area.min_days), area.cod_available, area.city, area.state
    else:  # nothing configured: deliver everywhere with the default estimate
        lo, hi, cod, city, state = DEFAULT_MIN_DAYS, DEFAULT_MAX_DAYS, True, "", ""

    today = timezone.localdate()
    earliest = today + timedelta(days=lo + HANDLING_DAYS)
    latest = today + timedelta(days=hi + HANDLING_DAYS)
    return {"pincode": pin, "valid": True, "serviceable": True, "cod_available": cod, "city": city, "state": state,
            "min_days": lo + HANDLING_DAYS, "max_days": hi + HANDLING_DAYS, "earliest": earliest, "latest": latest,
            "message": "Delivery available." + ("" if cod else " Cash on delivery is not available here.")}
