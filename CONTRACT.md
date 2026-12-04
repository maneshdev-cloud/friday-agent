# VeriDesk Friday — build contract (backend + frontend share this)

Owner: Friday (back brain). Engine: Gemini gemini-3.5-flash-lite. Deadline: working agent + demo before 23:59 IST Fri 4 Dec 2026.
Source of truth for behaviour: ~/workspace/your_files/veridesk-friday-brain-spec.md (read it first).

## Architecture (free tier only, no paid APIs)

- Backend: FastAPI. Serves the frontend static files and a WebSocket at /ws/call.
- LLM: Gemini gemini-3.5-flash-lite, key from env GEMINI_API_KEY, model from env GEMINI_MODEL (default gemini-3.5-flash-lite). Never hardcode a key. Never commit .env.
- Voice: the BROWSER does STT and TTS (Web Speech API: webkitSpeechRecognition lang hi-IN, speechSynthesis hi-IN voice). The backend does not do STT or TTS. The live call is a browser voice conversation. Chrome required, mic permission required.
- Booking store: SQLite (file bookings.db in backend dir, gitignored). Seed doctors: Dr Sharma, Dr Patel, Dr Iyer. Generate slots for the next 7 days, 10:00 and 11:00 and 16:00 and 17:00 each day, except Sunday closed. Tomorrow 10:00 for Dr Sharma must be free (the demo script books it).
- Mock mode: env MOCK_LLM=true makes the backend answer with scripted replies that follow the demo script (so the full flow can be tested with no Gemini key). Default false. When MOCK_LLM is false and no GEMINI_API_KEY is set, /api/health reports ok false and the WebSocket sends a clear error telling the user to set the key. Never fake a Gemini reply in real mode.
- PREEMPTIVE_GENERATION env toggle, default false. When true, the backend starts the next LLM answer early. Keep the toggle in the code even if the first version does not fully use it.

## WebSocket /ws/call (JSON messages)

Frontend sends:
- {"type": "start_call"} — start a new call session, backend replies with a greeting.
- {"type": "user_speech", "text": "..."} — one transcribed caller utterance.
- {"type": "end_call"} — end the call.

Backend sends (all events are real, never fake):
- {"type": "status", "state": "Listening" | "Thinking" | "Checking availability" | "Booking" | "Booking verified" | "Waiting" | "Callback raised" | "Ready", "detail": "short text"}
- {"type": "transcript", "role": "caller" | "agent", "text": "..."}
- {"type": "speak", "text": "..."} — text the frontend speaks with TTS and shows as the agent turn.
- {"type": "booking", "status": "not_booked" | "pending" | "verified" | "failed", "details": {"doctor": "...", "date": "...", "time": "...", "name": "...", "phone": "..."}, "receipt": {"booking_id": "APT-...", "db_verified": true} | null}
- {"type": "error", "message": "..."}

Status rules: "Booking verified" is sent ONLY on a real receipt with db_verified true in the current turn. "Checking availability" only when the availability tool actually runs. "Booking" only when the booking tool actually runs. "Waiting" on a timeout or watcher event. "Callback raised" only when a callback ticket is actually created.

## REST (for testing)

- GET /api/health — {"ok": true, "model": "gemini-3.5-flash-lite", "mock": false}
- GET /api/slots?doctor=Dr%20Sharma&date=YYYY-MM-DD — {"doctor": "...", "date": "...", "slots": ["10:00", "11:00", ...]}
- POST /api/book {"doctor": "...", "date": "...", "time": "...", "name": "...", "phone": "...", "idempotency_key": "..."} — returns the receipt {"ok": true, "db_verified": true, "booking_id": "APT-..."} or {"ok": false, "db_verified": false, "error": "..."}. Same idempotency key twice must NOT create two bookings.

## Booking rules (from the spec, never break these)

- Offer only slots the availability tool returned. Never invent a slot.
- Read back doctor, date, time, name, phone and get a clear yes before booking.
- One idempotency key per booking attempt. Reusing it returns the original receipt, no duplicate.
- "Booking verified" ONLY on db_verified true in the current turn.
- LLM timeout 10 seconds: on timeout, send status Waiting, tell the caller "one moment, I am checking", retry once, never invent an answer.
- Stuck tool watcher 11 seconds: on a stuck tool call, reconcile with the same idempotency key, create a callback ticket, send status "Callback raised", tell the caller the truth. Never claim the booking is done.

## Frontend display (from spec section 5)

- Live transcript: caller on one side, agent on the other, latest turn at the bottom. No fake turns.
- Status line: shows the latest status event only. Never a state without a real event.
- Booking panel: shows confirmed details; receipt (booking id, date, time, doctor) ONLY when db_verified is true; before that it shows "Not booked yet."
- Idle: transcript shows "No active call.", status shows "Ready for a call.", booking panel shows "Not booked yet."
- One big mic button to start/stop listening, one Start Call button, one End Call button. Keep it clean and simple. No extra features.

## Files

- backend/requirements.txt (fastapi, uvicorn, google-generativeai, python-dotenv)
- backend/main.py, brain.py, llm.py, tools.py, store.py, watcher.py
- backend/.env.example (GEMINI_API_KEY=, GEMINI_MODEL=gemini-3.5-flash-lite, PREEMPTIVE_GENERATION=false, MOCK_LLM=false, PORT=8000)
- frontend/index.html, app.js, style.css (vanilla JS, no build step, served by FastAPI static)
- tests/test_booking.py (unit tests for tools, idempotency, db_verified)
- README.md (how to run, how to set the key, how to demo)
