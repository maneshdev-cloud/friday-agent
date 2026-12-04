"""Booking tools for the VeriDesk voice agent.

Every function returns a plain dict. Success is only ever reported after a
row was actually written and read back from SQLite. Every failure returns
ok False with db_verified False and never claims success.
"""

from __future__ import annotations

import store
from store import DOCTORS, SLOT_TIMES


def _fail(error):
    return {"ok": False, "db_verified": False, "error": error}


def _receipt(row, replay=False):
    receipt = {
        "ok": True,
        "db_verified": bool(row["db_verified"]),
        "booking_id": row["booking_id"],
        "doctor": row["doctor"],
        "date": row["date"],
        "time": row["time"],
        "name": row["name"],
        "phone": row["phone"],
        "idempotency_key": row["idempotency_key"],
    }
    if replay:
        receipt["idempotent_replay"] = True
    return receipt


def list_available_slots(doctor, date, db_path=None):
    """Return only real free slots for this doctor and date."""
    if doctor not in DOCTORS:
        result = _fail("Unknown doctor. Available doctors are Dr Sharma, Dr Patel and Dr Iyer.")
        result["doctor"] = doctor
        result["date"] = date
        result["slots"] = []
        return result
    try:
        slots = store.free_slots(doctor, date, db_path=db_path)
    except Exception:
        result = _fail("Availability check failed. Please try again in a moment.")
        result["doctor"] = doctor
        result["date"] = date
        result["slots"] = []
        return result
    return {
        "ok": True,
        "db_verified": False,
        "doctor": doctor,
        "date": date,
        "slots": slots,
    }


def book_appointment(doctor, date, time, name, phone, idempotency_key, db_path=None):
    """Write a booking and return its receipt only after a read back.

    The same idempotency key twice returns the original receipt and creates
    no duplicate row.
    """
    store.init_db(db_path)
    if not idempotency_key or not str(idempotency_key).strip():
        return _fail("A booking needs an idempotency key. Please try again.")
    key = str(idempotency_key).strip()

    existing = store.get_booking_by_idempotency(key, db_path=db_path)
    if existing:
        return _receipt(existing, replay=True)

    if doctor not in DOCTORS:
        return _fail("Unknown doctor. Available doctors are Dr Sharma, Dr Patel and Dr Iyer.")
    if time not in SLOT_TIMES:
        return _fail("That time is not a clinic slot. Slots are 10:00, 11:00, 16:00 and 17:00.")
    if not store.is_valid_slot(doctor, date, time):
        return _fail("The clinic is closed on Sunday. Please pick another day.")
    clean_name = (name or "").strip()
    clean_phone = store.normalise_phone(phone or "")
    if not clean_name:
        return _fail("A name is needed to book the appointment.")
    if len(clean_phone) != 10:
        return _fail("A 10 digit phone number is needed to book the appointment.")
    if not store.is_slot_free(doctor, date, time, db_path=db_path):
        return _fail("That slot is already booked. Please pick another slot.")

    try:
        row = store.insert_booking(
            doctor, date, time, clean_name, clean_phone, key, db_path=db_path
        )
    except Exception:
        return _fail("The booking could not be saved. Please try again.")
    if row is None:
        return _fail("That slot was just taken. Please pick another slot.")
    if not row.get("db_verified"):
        return _fail("The booking was saved but not verified. Please try again.")
    return _receipt(row)


def get_operation_status(idempotency_key, db_path=None):
    """Reconcile a booking by its idempotency key.

    Returns the committed receipt when the booking went through, so a
    caller that timed out can learn the truth instead of guessing.
    """
    store.init_db(db_path)
    if not idempotency_key or not str(idempotency_key).strip():
        return {
            "ok": False,
            "db_verified": False,
            "committed": False,
            "reconciled": True,
            "error": "An idempotency key is needed to check a booking.",
        }
    row = store.get_booking_by_idempotency(str(idempotency_key).strip(), db_path=db_path)
    if row is None:
        return {
            "ok": False,
            "db_verified": False,
            "committed": False,
            "reconciled": True,
            "error": "No committed booking found for this key. The booking did not go through.",
        }
    receipt = _receipt(row, replay=True)
    receipt["committed"] = True
    receipt["reconciled"] = True
    return receipt
