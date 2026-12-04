# Demo recording notes: VeriDesk Friday voice agent

Record this tonight, Fri 4 Dec 2026. Length: about 60 to 90 seconds, from Start Call to End Call.

## 1. Setup

Do these steps in order before you press record.

1. On your laptop, open a terminal in the friday-agent folder.
2. Make backend/.env from backend/.env.example and put your real GEMINI_API_KEY in it. In the same file set GEMINI_MODEL=gemini-3.5-flash-lite and PREEMPTIVE_GENERATION=true. Leave MOCK_LLM out, or set MOCK_LLM=false. Never put your key in chat or in code, only in backend/.env.
3. Start the server in real mode with this exact command:
   backend/.venv/bin/python -m uvicorn main:app --app-dir backend --port 8000
   Run it through python -m. The direct backend/.venv/bin/uvicorn file does not start, because its first line still points at the old veridesk-friday folder path.
4. Open http://localhost:8000 in Chrome. Allow the mic when Chrome asks. Use Chrome only, the voice input needs it.
5. Check before recording, in a second tab open http://localhost:8000/api/health and confirm ok is true. Then open http://localhost:8000/api/slots?doctor=Dr%20Sharma&date=2026-12-05 and confirm 10:00 is in the list. If 10:00 is missing, that slot is already booked, so do not record until it is free again.
6. Quiet room, laptop charged, stable internet, browser window full screen.

Record in real mode only. Mock mode is for testing only. The submission needs a real Gemini call with your key in backend/.env. If health shows ok false, the key is missing, so fix backend/.env and restart the server.

## 2. The call script

Tap Start Call, wait for the greeting, then speak these lines in order. Speak slowly and clearly, one line at a time, and wait for the agent to finish each reply before you speak the next line.

1. Hello mujhe kal subah doctor se appointment chahiye.
2. Dr Sharma se subah 10 baje.
3. Mera naam Rahul hai number 98765 43210.
4. Haan sahi hai.
5. When the agent says Booking verified and reads out the booking id, tap End Call right away. Do not speak again after Booking verified.

Important: after the booking is verified, if you speak again the agent reads the details back again and the booking panel flips back to Not booked yet. So the Thank you line from the first draft of the script is dropped. End the call the moment you see Booking verified on screen.

What the agent should say at each step:

1. After line 1: Namaste, kis doctor se milna hai, aur kis time?
2. After line 2: Dr Sharma 10:00 baje free hain. Aapka naam aur phone number bata dijiye.
3. After line 3: Confirm kar leti hoon. 2026-12-05, 10:00, Dr Sharma, naam Rahul, number 9876543210. Ye sahi hai?
4. After line 4: Booking verified. Aapki appointment 2026-12-05 subah 10:00 Dr Sharma se confirm hai. Booking id APT, then the id. Dhanyavaad!

The exact booking id will be different in your recording. That is correct. The receipt is real only if the id on screen matches a real row in the database, which it will when the call runs in real mode.

## 3. What the camera should show

Keep the full dashboard on screen the whole time, so the judges can see the brain working live.

1. Status line at the top. It must move through Listening, then Thinking, then Checking availability, then Booking, then Booking verified. Booking verified must appear only after the real receipt, at the very end.
2. Live transcript in the middle. Caller lines on one side, agent lines on the other, latest turn at the bottom. Each line must appear exactly once. No duplicate lines.
3. Booking panel on the side. It shows the details you confirmed, date 2026-12-05, time 10:00, doctor Dr Sharma, name Rahul. Before the booking it says Not booked yet. After Booking verified it shows the receipt with the booking id.
4. Hold the Booking verified screen for a few seconds before you tap End Call, so the receipt id is readable on video.

## 4. If something goes wrong while recording

1. Health shows ok false: the key is missing in backend/.env. Add it and restart the server.
2. Agent says the slot is not free: the 10:00 slot is already booked. Stop, check the slots link in section 1, and only record when 10:00 is free again.
3. Agent repeats the read back after Booking verified: you spoke after the booking. End the call at once instead, and record again from the start.
4. Mic does not listen: check Chrome mic permission, reload the page, and start the call again.

## 5. After recording

Check the video once before you submit it. The receipt id must be readable, the status line must show Booking verified at the end, and the transcript must have no duplicate lines. Keep the server running until the video is done, then stop it.
