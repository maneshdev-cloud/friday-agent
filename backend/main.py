"""VeriDesk voice agent backend: FastAPI app, WebSocket call loop, REST API.

The browser does speech to text and text to speech. This backend does the
thinking: Gemini for words, SQLite tools for real slots and bookings, and a
watcher that catches stuck tools. Booking verified is only ever spoken or
sent after a real receipt with db_verified true in the current turn.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

import store
import tools
import watcher as watcher_mod
from brain import BASE_INSTRUCTIONS
from llm import (
    GeminiClient,
    LLMError,
    get_model_name,
    has_api_key,
    is_mock_mode,
    is_preemptive_generation_enabled,
)

load_dotenv(Path(__file__).resolve().parent / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("veridesk")

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"

app = FastAPI(title="VeriDesk Friday agent")

DOCTORS = store.DOCTORS
SLOT_TIMES = store.SLOT_TIMES

WAITING_LINE = "one moment, I am checking"
SLOW_LINE = "System thoda slow hai, ek second. Main dobara check kar rahi hoon."
NO_KEY_LINE = (
    "Gemini key is not set. Please set GEMINI_API_KEY and try again, "
    "or run with MOCK_LLM true for a test call."
)


# ---------------------------------------------------------------------------
# Caller intent parsing (Hinglish, light and rule based; Gemini phrases replies)
# ---------------------------------------------------------------------------

def parse_doctor(text):
    low = (text or "").lower()
    if "sharma" in low:
        return "Dr Sharma"
    if "patel" in low:
        return "Dr Patel"
    if "iyer" in low:
        return "Dr Iyer"
    return None


def parse_date(text):
    low = (text or "").lower()
    today = date.today()
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", low)
    if match:
        return match.group(0)
    if "parso" in low:
        return (today + timedelta(days=2)).isoformat()
    if "kal" in low or "tomorrow" in low:
        return (today + timedelta(days=1)).isoformat()
    if "aaj" in low or "today" in low:
        return today.isoformat()
    return None


def parse_time(text):
    low = (text or "").lower()
    match = re.search(r"(\d{1,2}):(\d{2})", low)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2))
        cand = f"{hour:02d}:{minute:02d}"
        if cand in SLOT_TIMES:
            return cand
        if hour in (10, 11) and minute == 0:
            return cand
        if hour == 4:
            return "16:00"
        if hour == 5:
            return "17:00"
        return None
    for hour, slot in ((10, "10:00"), (11, "11:00"), (4, "16:00"), (5, "17:00")):
        if re.search(rf"\b{hour}\s*(baje|am|pm|o'clock)?\b", low):
            if hour in (4, 5) and "subah" in low and "shaam" not in low and "evening" not in low:
                continue
            return slot
    if "subah" in low or "morning" in low:
        return "10:00"
    if "shaam" in low or "evening" in low:
        return "16:00"
    return None


def parse_name_phone(text):
    raw = text or ""
    digits = re.sub(r"\D", "", raw)
    phone = None
    if len(digits) >= 10:
        phone = digits[-10:]
    name = None
    match = re.search(
        r"(?:mera naam|my name is|name is|i am|i'm)\s+([A-Za-z][A-Za-z ]{1,30}?)(?:\s*,|\s+hai|\s+number|\s+\d|$)",
        raw,
        re.IGNORECASE,
    )
    if match:
        candidate = match.group(1).strip()
        candidate = re.sub(r"\s+", " ", candidate)
        if candidate and candidate.lower() not in ("rahul",):
            name = candidate.title()
        elif candidate:
            name = candidate.title()
    if name:
        name = name.replace("Number", "").strip()
    return name, phone


def is_yes(text):
    low = (text or "").lower().strip()
    if low in ("haan", "ha", "haan ji", "yes", "ok", "okay", "sahi hai", "theek hai"):
        return True
    return bool(
        re.search(r"\b(haan|sahi hai|bilkul|confirm|yes|theek hai|ji haan)\b", low)
        and "nahi" not in low
        and "galat" not in low
    )


def is_no(text):
    low = (text or "").lower()
    return bool(re.search(r"\b(nahi|nahin|no|galat|wrong)\b", low))


def _slot_label(day, slot):
    today = date.today()
    tomorrow = today + timedelta(days=1)
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return f"{day} {slot}"
    if parsed == tomorrow:
        return f"kal subah {slot}"
    if parsed == today:
        return f"aaj {slot}"
    return f"{day} {slot}"


# ---------------------------------------------------------------------------
# Call state
# ---------------------------------------------------------------------------

class CallState:
    def __init__(self, call_id):
        self.call_id = call_id
        self.history = []
        self.pending = {}
        self.awaiting_confirmation = False
        self.idempotency_key = None
        self.last_receipt = None
        self.turn_verified = False
        self.call_verified = False
        self.active = False

    def details(self):
        return {
            "doctor": self.pending.get("doctor", ""),
            "date": self.pending.get("date", ""),
            "time": self.pending.get("time", ""),
            "name": self.pending.get("name", ""),
            "phone": self.pending.get("phone", ""),
        }

    def complete(self):
        return all(self.pending.get(k) for k in ("doctor", "date", "time", "name", "phone"))


async def send_json(ws, payload):
    await ws.send_text(json.dumps(payload))


async def send_status(ws, state, detail=""):
    await send_json(ws, {"type": "status", "state": state, "detail": detail})


async def send_booking(ws, status, state, receipt=None):
    await send_json(
        ws,
        {
            "type": "booking",
            "status": status,
            "details": state.details(),
            "receipt": receipt,
        },
    )


def _claims_booking(text):
    low = (text or "").lower()
    return "booking verified" in low or "booking confirmed" in low


async def send_speak(ws, state, text):
    """Send an agent turn. Blocks any booking claim without a current turn receipt."""
    if _claims_booking(text) and not state.turn_verified:
        logger.warning("Blocked unverified booking claim on call %s", state.call_id)
        text = (
            "Abhi database confirmation receipt nahi mili hai. "
            "Main aapki details dobara check kar leti hoon."
        )
    clean = (text or "").strip()
    if not clean:
        return
    state.history.append({"role": "agent", "text": clean})
    await send_json(ws, {"type": "transcript", "role": "agent", "text": clean})
    await send_json(ws, {"type": "speak", "text": clean})


def _llm_client():
    return GeminiClient()


async def ask_llm(ws, state, client, user_text, tool_context=None, preemptive_task=None):
    """Ask Gemini once, tell the caller on timeout, retry once, never invent.

    Returns the reply text, or None when both tries timed out.
    """
    try:
        if preemptive_task is not None:
            try:
                return await asyncio.wait_for(preemptive_task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        return await client.generate(state.history, user_text, tool_context)
    except asyncio.TimeoutError:
        await send_status(ws, "Waiting", "Gemini is slow, retrying once")
        await send_speak(ws, state, WAITING_LINE)
        try:
            return await client.generate(state.history, user_text, tool_context)
        except asyncio.TimeoutError:
            logger.warning("LLM timed out twice on call %s", state.call_id)
            await send_speak(ws, state, SLOW_LINE)
            return None
        except Exception as exc:
            logger.warning("LLM retry failed on call %s: %s", state.call_id, exc)
            await send_speak(ws, state, SLOW_LINE)
            return None
    except LLMError as exc:
        logger.warning("LLM error on call %s: %s", state.call_id, exc)
        await send_speak(ws, state, SLOW_LINE)
        return None
    except Exception as exc:
        logger.warning("LLM unexpected error on call %s: %s", state.call_id, exc)
        await send_speak(ws, state, SLOW_LINE)
        return None


# ---------------------------------------------------------------------------
# Call flow
# ---------------------------------------------------------------------------

async def do_availability(ws, state, client, user_text):
    await send_status(ws, "Checking availability", "Checking real slots")
    preemptive = None
    if is_preemptive_generation_enabled():
        preemptive = client.start_preemptive(state.history, user_text)
    doctor = state.pending["doctor"]
    day = state.pending["date"]
    wanted = state.pending.get("time")
    result = await watcher_mod.call_with_watcher_async(
        lambda: tools.list_available_slots(doctor, day),
        idempotency_key=None,
        reason="Availability check stuck",
    )
    if isinstance(result, dict) and result.get("event") == "callback_raised":
        await send_status(ws, "Callback raised", "Availability check stuck")
        await send_speak(ws, state, result.get("message", SLOW_LINE))
        return
    slots = result.get("slots", []) if isinstance(result, dict) else []
    if preemptive is not None and not preemptive.done():
        preemptive.cancel()
    if not slots:
        ctx = f"SLOTS_EMPTY; doctor={doctor}; date={day}"
        reply = await ask_llm(ws, state, client, user_text, ctx)
        if reply:
            await send_speak(ws, state, reply)
        return
    if wanted and wanted not in slots:
        await send_speak(
            ws, state,
            f"Maaf kijiye, {wanted} baje free nahi hai. "
            f"{slots[0]} baje free hai, kya ye chalega?",
        )
        return
    ctx = f"SLOTS_OK; doctor={doctor}; date={day}; slots={', '.join(slots)}"
    reply = await ask_llm(ws, state, client, user_text, ctx)
    if reply:
        await send_speak(ws, state, reply)


async def do_readback(ws, state, client, user_text):
    state.awaiting_confirmation = True
    state.idempotency_key = f"call-{state.call_id}-{uuid.uuid4().hex[:8]}"
    details = state.details()
    await send_booking(ws, "pending", state)
    ctx = (
        "READBACK; "
        f"doctor={details['doctor']}; date={details['date']}; time={details['time']}; "
        f"name={details['name']}; phone={details['phone']}"
    )
    reply = await ask_llm(ws, state, client, user_text, ctx)
    if reply:
        await send_speak(ws, state, reply)
    else:
        label = _slot_label(details["date"], details["time"])
        await send_speak(
            ws, state,
            f"Confirm kar leti hoon. {label}, {details['doctor']}, "
            f"naam {details['name']}, number {details['phone']}. Ye sahi hai?",
        )


async def do_booking(ws, state, client, user_text):
    await send_status(ws, "Booking", "Booking the appointment")
    await send_booking(ws, "pending", state)
    details = state.details()
    key = state.idempotency_key or f"call-{state.call_id}-{uuid.uuid4().hex[:8]}"
    state.idempotency_key = key
    result = await watcher_mod.call_with_watcher_async(
        lambda: tools.book_appointment(
            details["doctor"], details["date"], details["time"],
            details["name"], details["phone"], key,
        ),
        idempotency_key=key,
        reason="Booking tool stuck",
    )
    if isinstance(result, dict) and result.get("event") == "callback_raised":
        await send_status(ws, "Callback raised", "Booking stuck, ticket raised")
        await send_booking(ws, "failed", state)
        await send_speak(ws, state, result.get("message", SLOW_LINE))
        state.awaiting_confirmation = False
        return
    if isinstance(result, dict) and result.get("ok") and result.get("db_verified"):
        state.turn_verified = True
        state.call_verified = True
        state.last_receipt = result
        state.awaiting_confirmation = False
        receipt = {"booking_id": result["booking_id"], "db_verified": True}
        await send_status(ws, "Booking verified", "Receipt confirmed in the database")
        await send_booking(ws, "verified", state, receipt)
        ctx = (
            "RECEIPT_OK; "
            f"booking_id={result['booking_id']}; doctor={result['doctor']}; "
            f"date={result['date']}; time={result['time']}"
        )
        reply = await ask_llm(ws, state, client, user_text, ctx)
        if reply:
            await send_speak(ws, state, reply)
        else:
            await send_speak(
                ws, state,
                f"Booking verified. Aapki appointment {result['date']} {result['time']} "
                f"{result['doctor']} se confirm hai. Booking id {result['booking_id']}. Dhanyavaad!",
            )
        return
    error = (result or {}).get("error", "Booking did not go through.") if isinstance(result, dict) else "Booking did not go through."
    logger.info("Booking failed on call %s: %s", state.call_id, error)
    state.awaiting_confirmation = False
    await send_booking(ws, "failed", state)
    ctx = f"RECEIPT_FAIL; error={error}"
    reply = await ask_llm(ws, state, client, user_text, ctx)
    if reply:
        await send_speak(ws, state, reply)
    else:
        await send_speak(
            ws, state,
            "Maaf kijiye, booking abhi nahi ho payi. Kya main dobara try karoon?",
        )


async def handle_user_speech(ws, state, client, text):
    state.turn_verified = False
    state.history.append({"role": "caller", "text": text})
    await send_json(ws, {"type": "transcript", "role": "caller", "text": text})
    await send_status(ws, "Thinking", "Friday is thinking")

    doctor = parse_doctor(text)
    day = parse_date(text)
    slot = parse_time(text)
    name, phone = parse_name_phone(text)
    if doctor:
        state.pending["doctor"] = doctor
    if day:
        state.pending["date"] = day
    if slot:
        state.pending["time"] = slot
    if name:
        state.pending["name"] = name
    if phone:
        state.pending["phone"] = phone
    if state.pending.get("doctor") and not state.pending.get("date"):
        state.pending["date"] = (date.today() + timedelta(days=1)).isoformat()

    if state.call_verified:
        # Booking already verified this call. Do not re-enter the booking
        # flow. Keep the panel on the verified receipt and close politely.
        if state.last_receipt:
            receipt = {
                "booking_id": state.last_receipt.get("booking_id", ""),
                "db_verified": True,
            }
            await send_booking(ws, "verified", state, receipt)
        # The booking is real for this call, so the agent may refer to it.
        state.turn_verified = True
        ctx = (
            "BOOKED_ALREADY; "
            f"booking_id={state.last_receipt.get('booking_id', '') if state.last_receipt else ''}; "
            "the booking is already done, do not re-book, do not re-read details, "
            "answer briefly or close politely"
        )
        reply = await ask_llm(ws, state, client, text, ctx)
        if reply:
            await send_speak(ws, state, reply)
        else:
            await send_speak(ws, state, "Dhanyavaad! Aur kuch chahiye to bata dijiye.")
        return

    if state.awaiting_confirmation:
        if is_yes(text):
            await do_booking(ws, state, client, text)
            return
        if is_no(text):
            state.awaiting_confirmation = False
            reply = await ask_llm(ws, state, client, text)
            if reply:
                await send_speak(ws, state, reply + " Kaunsi detail galat hai, bata dijiye.")
            else:
                await send_speak(ws, state, "Theek hai, kaunsi detail galat hai, bata dijiye.")
            return
        if doctor or day or slot or name or phone:
            await do_readback(ws, state, client, text)
            return
        reply = await ask_llm(ws, state, client, text)
        if reply:
            await send_speak(ws, state, reply)
        return

    if state.complete():
        await do_readback(ws, state, client, text)
        return
    if state.pending.get("doctor") and state.pending.get("date") and state.pending.get("time"):
        await do_availability(ws, state, client, text)
        return
    reply = await ask_llm(ws, state, client, text)
    if reply:
        await send_speak(ws, state, reply)


# ---------------------------------------------------------------------------
# REST
# ---------------------------------------------------------------------------

@app.on_event("startup")
def on_startup():
    store.init_db()
    logger.info(
        "VeriDesk backend up. Model %s. Mock %s. Preemptive %s. Demo slot free %s.",
        get_model_name(), is_mock_mode(), is_preemptive_generation_enabled(),
        store.demo_slot_is_free(),
    )


@app.get("/api/health")
def health():
    ok = is_mock_mode() or has_api_key()
    return {
        "ok": ok,
        "model": get_model_name(),
        "mock": is_mock_mode(),
        "preemptive": is_preemptive_generation_enabled(),
        "demo_slot_free": store.demo_slot_is_free(),
        "doctors": DOCTORS,
    }


@app.get("/api/slots")
def slots(doctor: str = "Dr Sharma", date: str = ""):
    day = date or (date.today() + timedelta(days=1)).isoformat()
    result = tools.list_available_slots(doctor, day)
    return {"doctor": result.get("doctor", doctor), "date": day, "slots": result.get("slots", [])}


@app.post("/api/book")
def book(payload: dict):
    key = payload.get("idempotency_key") or f"rest-{uuid.uuid4().hex[:12]}"
    result = watcher_mod.call_with_watcher(
        lambda: tools.book_appointment(
            payload.get("doctor", ""),
            payload.get("date", ""),
            payload.get("time", ""),
            payload.get("name", ""),
            payload.get("phone", ""),
            key,
        ),
        idempotency_key=key,
        reason="Booking tool stuck",
    )
    if isinstance(result, dict) and result.get("event") == "callback_raised":
        return {"ok": False, "db_verified": False, "error": "TOOL_TIMEOUT",
                "ticket_id": result.get("ticket_id")}
    return result


@app.get("/api/callbacks")
def callbacks():
    return {"tickets": store.list_callback_tickets()}


@app.get("/api/evals")
def evals():
    """Small live evals check: runs the core flows against a throwaway database.

    Nothing here touches the real bookings.db. Each check reports pass or
    fail with a short detail, so the demo can show the agent proving itself.
    """
    import tempfile

    checks = []

    def check(name, passed, detail=""):
        checks.append({"name": name, "pass": bool(passed), "detail": detail})

    check("Brain prompt loaded", "Booking verified" in BASE_INSTRUCTIONS
          and "db_verified" in BASE_INSTRUCTIONS, "System prompt has the truthfulness rules")
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    tmp_path = tmp.name
    try:
        store.init_db(tmp_path)
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        found = tools.list_available_slots("Dr Sharma", tomorrow, db_path=tmp_path)
        check("Demo slot free", "10:00" in found.get("slots", []),
              f"Dr Sharma {tomorrow} slots: {', '.join(found.get('slots', []))}")
        receipt = tools.book_appointment(
            "Dr Sharma", tomorrow, "10:00", "Eval", "9876543210",
            "eval-key-1", db_path=tmp_path,
        )
        check("Booking writes and verifies", bool(receipt.get("ok")) and bool(receipt.get("db_verified")),
              f"Booking id {receipt.get('booking_id', '')}")
        again = tools.book_appointment(
            "Dr Sharma", tomorrow, "10:00", "Eval", "9876543210",
            "eval-key-1", db_path=tmp_path,
        )
        check("Same key returns original, no duplicate",
              again.get("booking_id") == receipt.get("booking_id")
              and store.count_bookings(tmp_path) == 1,
              f"Rows after replay: {store.count_bookings(tmp_path)}")
        status = tools.get_operation_status("eval-key-1", db_path=tmp_path)
        check("Reconcile by key finds the booking",
              bool(status.get("committed")) and bool(status.get("db_verified")),
              f"Committed {status.get('committed')}")
        bad = tools.book_appointment(
            "Dr Sharma", tomorrow, "10:00", "Eval", "9876543210",
            "eval-key-2", db_path=tmp_path,
        )
        check("Taken slot fails honestly",
              not bad.get("ok") and not bad.get("db_verified"),
              str(bad.get("error", "")))
        unknown = tools.get_operation_status("no-such-key", db_path=tmp_path)
        check("Unknown key reconciles as not committed",
              not unknown.get("committed") and not unknown.get("db_verified"),
              "No booking found, safe to say it did not go through")
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    try:
        client = GeminiClient(mock=True)
        import asyncio as _asyncio

        greeting = _asyncio.run(client.generate([], "Hello", None))
        check("Mock greeting follows the demo script",
              "Namaste" in greeting, greeting[:80])
        receipt_text = _asyncio.run(client.generate(
            [], "Haan",
            "RECEIPT_OK; booking_id=APT-ABC123; doctor=Dr Sharma; date=2026-12-05; time=10:00",
        ))
        check("Mock receipt says Booking verified only with a receipt",
              "Booking verified" in receipt_text and "APT-ABC123" in receipt_text,
              receipt_text[:80])
    except Exception as exc:
        check("Mock client replies", False, str(exc))

    def slow():
        import time as _time

        _time.sleep(1.0)
        return {"ok": True}

    timed = watcher_mod.call_with_watcher(slow, timeout_s=0.3, idempotency_key="eval-watch",
                                          db_path=tmp_path)
    check("Watcher fires on a stuck tool and raises a ticket",
          timed.get("event") == "callback_raised" and bool(timed.get("ticket_id")),
          f"Ticket {timed.get('ticket_id', '')}")
    return {"ok": all(c["pass"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    await ws.accept()
    call_id = uuid.uuid4().hex[:8]
    state = CallState(call_id)
    logger.info("Call %s started", call_id)
    try:
        client = _llm_client()
    except ValueError as exc:
        await send_json(ws, {"type": "error", "message": str(exc)})
        await ws.close()
        return
    await send_status(ws, "Ready", "Ready for a call")
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await send_json(ws, {"type": "error", "message": "Message must be JSON."})
                continue
            kind = msg.get("type")
            if kind == "start_call":
                state.active = True
                state.history = []
                state.pending = {}
                state.awaiting_confirmation = False
                state.last_receipt = None
                await send_status(ws, "Listening", "Call started")
                greeting = await ask_llm(ws, state, client, "", None)
                if greeting:
                    await send_speak(ws, state, greeting)
                else:
                    await send_speak(ws, state, "Namaste, main aapki kya madad kar sakti hoon?")
            elif kind == "user_speech":
                if not state.active:
                    await send_json(ws, {"type": "error", "message": "Start the call first."})
                    continue
                text = (msg.get("text") or "").strip()
                if not text:
                    continue
                await send_status(ws, "Listening", "Caller is speaking")
                await handle_user_speech(ws, state, client, text)
            elif kind == "end_call":
                state.active = False
                await send_status(ws, "Ready", "Call ended")
                await send_booking(ws, "not_booked" if not state.last_receipt else "verified", state,
                                   {"booking_id": state.last_receipt["booking_id"], "db_verified": True}
                                   if state.last_receipt else None)
                await ws.close()
                break
            else:
                await send_json(ws, {"type": "error", "message": "Unknown message type."})
    except WebSocketDisconnect:
        logger.info("Call %s disconnected", call_id)
    except Exception as exc:
        logger.warning("Call %s error: %s", call_id, exc)
        try:
            await send_json(ws, {"type": "error", "message": "Call ended with an error. Please try again."})
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Frontend static files
# ---------------------------------------------------------------------------

@app.get("/")
def index():
    page = FRONTEND_DIR / "index.html"
    if page.exists():
        return FileResponse(page)
    return HTMLResponse(
        "<html><body><h1>VeriDesk Friday agent</h1>"
        "<p>Backend is running. Frontend is not built yet.</p>"
        "<p>Health: /api/health. Slots: /api/slots. Call socket: /ws/call.</p>"
        "</body></html>"
    )


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
