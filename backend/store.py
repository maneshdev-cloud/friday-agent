"""SQLite booking store for the VeriDesk voice agent.

One file, bookings.db, lives next to this module. Doctors and slots are
generated, never invented at call time: slots exist for the next 7 days at
10:00, 11:00, 16:00 and 17:00, Sunday closed. A booking is a row; a slot is
free exactly when no booking row covers it.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import uuid
from datetime import date, timedelta
from pathlib import Path

DOCTORS = ["Dr Sharma", "Dr Patel", "Dr Iyer"]
SLOT_TIMES = ["10:00", "11:00", "16:00", "17:00"]

_LOCK = threading.Lock()


def get_db_path(db_path=None):
    if db_path:
        return Path(db_path)
    return Path(__file__).resolve().parent / "bookings.db"


def connect(db_path=None):
    path = get_db_path(db_path)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path=None):
    """Create the tables if they do not exist yet. Safe to call on every start."""
    path = get_db_path(db_path)
    with _LOCK:
        conn = connect(path)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS bookings (
                    booking_id TEXT PRIMARY KEY,
                    doctor TEXT NOT NULL,
                    date TEXT NOT NULL,
                    time TEXT NOT NULL,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    db_verified INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_slot
                    ON bookings (doctor, date, time);
                CREATE TABLE IF NOT EXISTS callback_tickets (
                    ticket_id TEXT PRIMARY KEY,
                    idempotency_key TEXT,
                    reason TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()
    return path


def slot_dates(days=7, start=None):
    """Dates with slots for the next 7 days, Sunday closed."""
    first = start or date.today()
    out = []
    for offset in range(days):
        day = first + timedelta(days=offset)
        if day.weekday() == 6:
            continue
        out.append(day)
    return out


def is_valid_slot(doctor, day, time):
    if doctor not in DOCTORS:
        return False
    if time not in SLOT_TIMES:
        return False
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return False
    if parsed.weekday() == 6:
        return False
    return True


def generated_slots(doctor, day):
    """All slots the clinic offers for this doctor and date, before bookings."""
    if doctor not in DOCTORS:
        return []
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return []
    if parsed.weekday() == 6:
        return []
    return list(SLOT_TIMES)


def booked_times(doctor, day, db_path=None):
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT time FROM bookings WHERE doctor = ? AND date = ?",
            (doctor, day),
        ).fetchall()
        return {row["time"] for row in rows}
    finally:
        conn.close()


def free_slots(doctor, day, db_path=None):
    """Only real free slots: generated slots minus booked rows."""
    taken = booked_times(doctor, day, db_path=db_path)
    return [t for t in generated_slots(doctor, day) if t not in taken]


def is_slot_free(doctor, day, time, db_path=None):
    return time in free_slots(doctor, day, db_path=db_path)


def new_booking_id():
    return "APT-" + uuid.uuid4().hex[:6].upper()


def new_ticket_id():
    return "TCK-" + uuid.uuid4().hex[:5].upper()


def _now_iso():
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")


def get_booking_by_idempotency(idempotency_key, db_path=None):
    if not idempotency_key:
        return None
    conn = connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM bookings WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_booking_by_id(booking_id, db_path=None):
    conn = connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM bookings WHERE booking_id = ?",
            (booking_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def count_bookings(db_path=None):
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT COUNT(*) AS n FROM bookings").fetchone()
        return int(row["n"])
    finally:
        conn.close()


def insert_booking(doctor, day, time, name, phone, idempotency_key, db_path=None):
    """Insert one booking row and read it back. Returns the row dict or None.

    The caller must already hold the write lock and have checked the slot
    inside the same transaction; this helper only does the insert plus
    read back so tools.py can keep the atomic check in one place.
    """
    booking_id = new_booking_id()
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            clash = conn.execute(
                "SELECT booking_id FROM bookings WHERE doctor = ? AND date = ? AND time = ?",
                (doctor, day, time),
            ).fetchone()
            if clash:
                conn.rollback()
                return None
            conn.execute(
                """
                INSERT INTO bookings
                (booking_id, doctor, date, time, name, phone, idempotency_key, db_verified, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (booking_id, doctor, day, time, name, phone, idempotency_key, _now_iso()),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        row = conn.execute(
            "SELECT * FROM bookings WHERE booking_id = ?",
            (booking_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_callback_ticket(idempotency_key, reason, details="", db_path=None):
    ticket_id = new_ticket_id()
    conn = connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO callback_tickets
            (ticket_id, idempotency_key, reason, details, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ticket_id, idempotency_key or "", reason, details or "", _now_iso()),
        )
        conn.commit()
        return {
            "ticket_id": ticket_id,
            "idempotency_key": idempotency_key or "",
            "reason": reason,
            "details": details or "",
        }
    finally:
        conn.close()


def list_callback_tickets(db_path=None):
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM callback_tickets ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def normalise_phone(phone):
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) > 10:
        digits = digits[-10:]
    return digits


def tomorrow_iso():
    return (date.today() + timedelta(days=1)).isoformat()


def demo_slot_is_free(db_path=None):
    """The demo books Dr Sharma tomorrow at 10:00. Report if that slot is free."""
    return is_slot_free("Dr Sharma", tomorrow_iso(), "10:00", db_path=db_path)


def db_env_flag(name, default=False):
    return os.getenv(name, "true" if default else "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
