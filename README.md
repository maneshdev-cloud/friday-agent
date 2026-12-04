# VeriDesk Friday agent

A clinic voice agent that books appointments in Hinglish. Friday is the brain. Gemini is the live engine. The browser does speech to text and text to speech. This backend does the thinking, the slot checks, and the bookings.

## What it does

1. Greets the caller in Hinglish and asks how it can help.
2. Checks real free slots in SQLite, never invents a slot.
3. Reads back doctor, date, time, name, and phone, and waits for a clear yes.
4. Books only after that yes, with one idempotency key per attempt.
5. Says Booking verified only after a real receipt with db_verified true in the current turn.
6. On a slow Gemini answer it says one moment, I am checking, and retries once.
7. On a stuck tool call the 11 second watcher reconciles by idempotency key, raises a callback ticket, and tells the caller the truth.

## Run it

1. Create the venv and install deps (first time only):
   `python3 -m venv backend/.venv`
   `backend/.venv/bin/pip install -r backend/requirements.txt`
2. Copy the env example and add your key:
   `cp backend/.env.example backend/.env`
   Set GEMINI_API_KEY in backend/.env. Never put a real key in code or chat.
3. Start the server:
   `MOCK_LLM=true backend/.venv/bin/python -m uvicorn main:app --app-dir backend --port 8000`
   For a real Gemini call leave MOCK_LLM out and set the key first.
4. Open http://localhost:8000 in Chrome. Health check: http://localhost:8000/api/health

Mock mode needs no key and follows the demo script, so you can test the full call flow today. Real mode with no key set reports ok false on /api/health and the call socket sends a clear error naming GEMINI_API_KEY. It never fakes a Gemini reply.

## Demo call

Use the mock server, open the frontend, start a call, and say these lines in order:

1. Hello, mujhe kal subah doctor se appointment chahiye.
2. Dr Sharma se, subah 10 baje.
3. Mera naam Rahul hai, number 98765 43210.
4. Haan, sahi hai.

You will see Checking availability, then the read back, then Booking, then Booking verified with a real booking id like APT-XXXXXX. Dr Sharma tomorrow at 10:00 is kept free in a fresh database for this demo.

## API

1. GET /api/health returns ok, model, mock flag, and whether the demo slot is free.
2. GET /api/slots?doctor=Dr%20Sharma&date=YYYYMMDD returns real free slots. Use a real calendar date in year month day order.
3. POST /api/book takes doctor, date, time, name, phone, and idempotency_key, and returns the receipt. The same key twice returns the original receipt and creates no second booking.
4. GET /api/evals runs the small live evals check against a throwaway database and reports each check as pass or fail.
5. GET /api/callbacks lists callback tickets raised by the watcher.
6. WebSocket /ws/call takes start_call, user_speech, and end_call, and sends status, transcript, speak, booking, and error events exactly as the contract defines.

## Files

1. backend/main.py is the FastAPI app, the WebSocket call loop, and the REST API.
2. backend/brain.py is the system prompt, copied word for word from section 2 of the brain spec.
3. backend/llm.py is the Gemini client, mock mode, 10 second timeout, and the preemptive generation toggle.
4. backend/store.py is the SQLite store, doctors, slots, and callback tickets.
5. backend/tools.py is list_available_slots, book_appointment, and get_operation_status.
6. backend/watcher.py is the 11 second stuck tool watcher.
7. tests/test_booking.py is the unit tests for slots, booking, idempotency, and reconcile.

## Tests

Run: `backend/.venv/bin/python -m pytest tests/test_booking.py -v`
Or without pytest: `backend/.venv/bin/python tests/test_booking.py`
Also try: `curl http://localhost:8000/api/evals` while the server is running.

## Env vars

1. GEMINI_API_KEY: your Gemini key, blank in the example, never commit a real one.
2. GEMINI_MODEL: default gemini-3.5-flash-lite.
3. PREEMPTIVE_GENERATION: default false. Set true in local .env only for the final demo.
4. MOCK_LLM: default false. Set true to test with no key.
5. PORT: default 8000.

## Notes for the demo

1. Keep PREEMPTIVE_GENERATION false in normal runs to save Gemini requests. Set it true in local .env only for the final demo.
2. The database file backend/bookings.db is gitignored. Delete it to start fresh with all demo slots free.
3. Sunday is closed, so no slots are offered on Sunday.
