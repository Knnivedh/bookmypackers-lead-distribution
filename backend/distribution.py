"""Lead-distribution engine: pure logic, unit-testable without a database.

Rules implemented
-----------------
1. Lead validation (name, Indian mobile, email, cities, future move date).
2. Vendor matching by city / service area.
3. At most MAX_VENDORS (5) vendors per lead; aim for at least 3 when available.
4. Round-robin fairness: least total assignments first, then longest-waiting.
5. Duplicate prevention key: phone + from_city + to_city + move_date.
6. Capacity guard: vendors at their open-assignment capacity are skipped.
"""
from __future__ import annotations

import re
from datetime import date

MAX_VENDORS = 5
MIN_TARGET_VENDORS = 3
PHONE_RE = re.compile(r"^[6-9]\d{9}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HOME_SIZES = {"1BHK", "2BHK", "3BHK", "4BHK+", "Office", "Vehicle", "Few Items"}


def normalise_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    return digits


def validate_lead(data: dict, today: date | None = None) -> list[str]:
    """Return a list of validation errors (empty = valid)."""
    today = today or date.today()
    errors: list[str] = []
    if len((data.get("name") or "").strip()) < 3:
        errors.append("name must be at least 3 characters")
    if not PHONE_RE.match(normalise_phone(data.get("phone", ""))):
        errors.append("phone must be a valid 10-digit Indian mobile number")
    if not EMAIL_RE.match((data.get("email") or "").strip()):
        errors.append("email is invalid")
    if not (data.get("from_city") or "").strip():
        errors.append("from_city is required")
    if not (data.get("to_city") or "").strip():
        errors.append("to_city is required")
    try:
        move_date = date.fromisoformat(str(data.get("move_date")))
        if move_date < today:
            errors.append("move_date cannot be in the past")
    except (TypeError, ValueError):
        errors.append("move_date must be YYYY-MM-DD")
    if data.get("home_size") not in HOME_SIZES:
        errors.append(f"home_size must be one of {sorted(HOME_SIZES)}")
    return errors


def duplicate_key(data: dict) -> tuple:
    return (
        normalise_phone(data.get("phone", "")),
        (data.get("from_city") or "").strip().lower(),
        (data.get("to_city") or "").strip().lower(),
        str(data.get("move_date")),
    )


def vendor_matches(vendor: dict, lead: dict) -> bool:
    if not vendor.get("active", True):
        return False
    areas = {a.strip().lower() for a in vendor.get("service_areas", [])}
    areas.add((vendor.get("city") or "").strip().lower())
    return (lead.get("from_city") or "").strip().lower() in areas


def select_vendors(vendors: list[dict], lead: dict,
                   max_vendors: int = MAX_VENDORS,
                   exclude_ids: set | None = None) -> list[dict]:
    """Pick vendors fairly (round-robin).

    Sort key: fewest lifetime assignments, then earliest last-assigned time,
    then highest rating as a tie-breaker. Vendors at capacity are skipped.
    """
    exclude_ids = exclude_ids or set()
    eligible = [
        v for v in vendors
        if v["id"] not in exclude_ids
        and vendor_matches(v, lead)
        and v.get("open_assignments", 0) < v.get("capacity", 10)
    ]
    eligible.sort(key=lambda v: (
        v.get("total_assigned", 0),
        v.get("last_assigned_at") or "",
        -float(v.get("rating", 0)),
    ))
    return eligible[:max_vendors]


# Lead lifecycle: new -> assigned -> quoted -> booked -> completed
#                              \-> cancelled (from any open state)
LEAD_TRANSITIONS = {
    "new": {"assigned", "cancelled"},
    "assigned": {"quoted", "booked", "cancelled"},
    "quoted": {"booked", "cancelled"},
    "booked": {"completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


def can_transition(current: str, target: str) -> bool:
    return target in LEAD_TRANSITIONS.get(current, set())
