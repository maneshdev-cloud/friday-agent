# Status report: VeriDesk Friday voice agent

Checked Fri 4 Dec 2026, afternoon IST. Build folder: friday-agent. Deadline given for this check: tonight 23:59 IST.

## Fixed after this check

1. Post booking Thank you bug is FIXED. The agent no longer re-reads the details after Booking verified. A regression run after the fix (full demo script plus Thank you, mock mode) ended with the agent closing politely ("Dhanyavaad! Aur kuch chahiye? Nahi to aapka din shubh ho.") and the booking staying verified with receipt APT-86AE1B, db_verified true. It never flipped back to pending. The fix is in backend/main.py (a call level verified flag that keeps the panel on the verified receipt and routes post booking speech to a closing) and backend/llm.py (a BOOKED_ALREADY mock reply). The test booking was deleted after the run, so the demo slot is free again. DEMO_NOTES.md now restores the Thank you line and the closing.
2. Code is pushed to GitHub maneshdev-cloud/friday-agent, branch main, commit 40125af288f157938e6597231e224699d363c31d. All 17 files are in the repo. The README on GitHub now starts with backend/.venv/bin/python -m uvicorn (the working form).

## What works

All of this was seen live in this check, not assumed.

1. Backend starts in mock mode and answers health. GET /api/health returns ok true, model gemini-3.5-flash-lite, mock true, demo slot free true.
2. Unit tests: 10 passed, 0 failed. Command used: backend/.venv/bin/python -m pytest tests/test_booking.py -v. Covers free slots, Sunday closed, unknown doctor, booking success, duplicate key creates no second row, taken slot fails, bad phone fails, booked slot leaves availability, and reconcile by key.
3. Live evals: GET /api/evals returns ok true, 10 checks passed, 0 failed. Covers brain prompt loaded, demo slot free, booking writes and verifies, same key returns original, reconcile by key, taken slot fails honestly, unknown key reconciles as not committed, mock greeting, mock receipt, and watcher fires on a stuck tool.
4. Full demo call over the WebSocket in mock mode, using the exact caller lines from the spec. Start call, then the 5 caller lines, then end call. The call closed cleanly.
5. Receipt from the live run: APT-DBC9F3, Dr Sharma, 2026-12-05, 10:00, name Rahul, phone 9876543210, db_verified true. The booking is a real row in backend/bookings.db, checked directly. After the call, GET /api/slots showed 10:00 gone for Dr Sharma on 2026-12-05, only 11:00, 16:00 and 17:00 left. The test booking was then deleted, the database now holds 0 bookings, and the demo slot is free again for MJ to record. Verified after the delete: health shows demo slot free true and slots show 10:00 free again.
6. Status line moved in the right order: Ready, Listening, Thinking, Checking availability, Thinking, Booking, Booking verified. Booking verified appeared only after the real receipt with db_verified true, and only in that one step. No status appeared without a real event behind it.
7. Duplicate transcript fix holds. In the live run each caller line arrived exactly once as a transcript event, and each agent reply arrived exactly once as a transcript event plus one speak event with the same text. The frontend speak handler dedupes the speak event against the last agent turn, and the speech recognition handler adds no local caller turn, so the screen shows each line once. The frontend code was read to confirm both fixes. No duplicate lines were seen in the event log.
8. Frontend serves: GET / returns 200, GET /app.js returns 200, GET /style.css returns 200. node --check on frontend/app.js passes.
9. Real mode with no key behaves correctly. Started with no MOCK_LLM and no GEMINI_API_KEY set. GET /api/health returns ok false, mock false. The WebSocket sends one clear error naming GEMINI_API_KEY, then closes. It never fakes a Gemini reply.

## What does not work, or is not verified

1. Real Gemini live call: NOT verified. No key was available to this check, and no key was used, borrowed or invented. MJ must put his own key in backend/.env and record in real mode. The live call, the real voice timing, and PREEMPTIVE_GENERATION=true are all untested until he does that.
2. The 500 query suite from the spec checklist was NOT run in this check. It lives with the old repo, which this check did not touch. The evals endpoint in this repo passed 10 out of 10, but that is not the same as the 500 query suite.
4. Real browser voice was NOT verified. The WebSocket contract, the transcript events, and the frontend dedupe code were all verified, but no live Chrome run with mic and speech recognition was done in this check. MJ will be the first to run the real browser call, in the demo recording.
5. Small environment quirk, not a code bug: the direct backend/.venv/bin/uvicorn file does not start, because its first line still points at the old veridesk-friday folder path. Use backend/.venv/bin/python -m uvicorn instead. The same applies to pytest: use backend/.venv/bin/python -m pytest. The demo notes use the working form.

## What is needed to submit

1. MJ puts his GEMINI_API_KEY in backend/.env, with GEMINI_MODEL=gemini-3.5-flash-lite and PREEMPTIVE_GENERATION=true.
2. MJ records the demo video in real mode, following DEMO_NOTES.md in this folder. The demo slot is free right now: Dr Sharma, Sat 5 Dec 2026, 10:00.
3. The submission portal or form is still unknown. Nobody in this check found where the video goes.
4. The deadline is still open. The spec says the 10:30 IST deadline today has passed and a time change was mentioned but the new time was never announced. Until MJ confirms the new time, or confirms the submission is already done, the plan cannot be final. The working target used here is tonight 23:59 IST.

## Files

1. DEMO_NOTES.md in this folder: what MJ should record, step by step.
2. STATUS.md in this folder: this report.
3. No backend or frontend code was changed in this check. The only database change was deleting the one test booking APT-DBC9F3 after verifying it, so the demo slot is free again.
