"""Unit tests for the VeriDesk booking tools.

Run from the project root with the backend venv:
    backend/.venv/bin/python -m pytest tests/test_booking.py -v
Or plain python (no pytest needed):
    backend/.venv/bin/python tests/test_booking.py

Every test uses its own throwaway database file, never the real bookings.db.
"""

import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import store
import tools


def _tomorrow():
    return (date.today() + timedelta(days=1)).isoformat()


def _next_sunday():
    day = date.today()
    while day.weekday() != 6:
        day += timedelta(days=1)
    return day.isoformat()


class TestBookingTools(unittest.TestCase):
    def setUp(self):
        handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        handle.close()
        self.db_path = handle.name
        store.init_db(self.db_path)

    def tearDown(self):
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def test_list_available_slots_demo_slot_free(self):
        result = tools.list_available_slots("Dr Sharma", _tomorrow(), db_path=self.db_path)
        self.assertTrue(result["ok"])
        self.assertIn("10:00", result["slots"])
        self.assertEqual(result["slots"], ["10:00", "11:00", "16:00", "17:00"])

    def test_list_available_slots_unknown_doctor(self):
        result = tools.list_available_slots("Dr Nobody", _tomorrow(), db_path=self.db_path)
        self.assertFalse(result["ok"])
        self.assertFalse(result["db_verified"])
        self.assertEqual(result["slots"], [])

    def test_list_available_slots_sunday_closed(self):
        result = tools.list_available_slots("Dr Sharma", _next_sunday(), db_path=self.db_path)
        self.assertTrue(result["ok"])
        self.assertEqual(result["slots"], [])

    def test_book_appointment_success(self):
        receipt = tools.book_appointment(
            "Dr Sharma", _tomorrow(), "10:00", "Rahul", "9876543210",
            "test-key-success", db_path=self.db_path,
        )
        self.assertTrue(receipt["ok"])
        self.assertTrue(receipt["db_verified"])
        self.assertTrue(receipt["booking_id"].startswith("APT-"))
        self.assertEqual(receipt["doctor"], "Dr Sharma")
        self.assertEqual(receipt["time"], "10:00")
        row = store.get_booking_by_id(receipt["booking_id"], db_path=self.db_path)
        self.assertIsNotNone(row)
        self.assertEqual(row["name"], "Rahul")

    def test_book_appointment_duplicate_key_creates_no_second_row(self):
        first = tools.book_appointment(
            "Dr Sharma", _tomorrow(), "10:00", "Rahul", "9876543210",
            "test-key-dup", db_path=self.db_path,
        )
        second = tools.book_appointment(
            "Dr Sharma", _tomorrow(), "10:00", "Rahul", "9876543210",
            "test-key-dup", db_path=self.db_path,
        )
        self.assertEqual(second["booking_id"], first["booking_id"])
        self.assertTrue(second.get("idempotent_replay"))
        self.assertTrue(second["db_verified"])
        self.assertEqual(store.count_bookings(self.db_path), 1)

    def test_book_appointment_taken_slot_fails(self):
        tools.book_appointment(
            "Dr Sharma", _tomorrow(), "10:00", "Rahul", "9876543210",
            "test-key-first", db_path=self.db_path,
        )
        failed = tools.book_appointment(
            "Dr Sharma", _tomorrow(), "10:00", "Priya", "9876500000",
            "test-key-second", db_path=self.db_path,
        )
        self.assertFalse(failed["ok"])
        self.assertFalse(failed["db_verified"])
        self.assertIn("error", failed)
        self.assertEqual(store.count_bookings(self.db_path), 1)

    def test_book_appointment_failure_returns_db_verified_false(self):
        failed = tools.book_appointment(
            "Dr Sharma", _next_sunday(), "10:00", "Rahul", "9876543210",
            "test-key-sunday", db_path=self.db_path,
        )
        self.assertFalse(failed["ok"])
        self.assertFalse(failed["db_verified"])
        bad_phone = tools.book_appointment(
            "Dr Sharma", _tomorrow(), "11:00", "Rahul", "123",
            "test-key-phone", db_path=self.db_path,
        )
        self.assertFalse(bad_phone["ok"])
        self.assertFalse(bad_phone["db_verified"])
        self.assertEqual(store.count_bookings(self.db_path), 0)

    def test_booked_slot_leaves_availability(self):
        tools.book_appointment(
            "Dr Patel", _tomorrow(), "11:00", "Rahul", "9876543210",
            "test-key-avail", db_path=self.db_path,
        )
        result = tools.list_available_slots("Dr Patel", _tomorrow(), db_path=self.db_path)
        self.assertNotIn("11:00", result["slots"])
        self.assertIn("10:00", result["slots"])

    def test_get_operation_status_committed(self):
        receipt = tools.book_appointment(
            "Dr Iyer", _tomorrow(), "16:00", "Rahul", "9876543210",
            "test-key-status", db_path=self.db_path,
        )
        status = tools.get_operation_status("test-key-status", db_path=self.db_path)
        self.assertTrue(status["committed"])
        self.assertTrue(status["db_verified"])
        self.assertEqual(status["booking_id"], receipt["booking_id"])

    def test_get_operation_status_unknown_key(self):
        status = tools.get_operation_status("no-such-key", db_path=self.db_path)
        self.assertFalse(status["committed"])
        self.assertFalse(status["db_verified"])
        self.assertTrue(status["reconciled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
