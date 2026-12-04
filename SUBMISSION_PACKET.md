# Submission packet: Friday Agent (VeriDesk Mini Hackathon)

Keep this ready. When the organisers share the submission link, paste from here. Do not submit before the demo video is recorded.

## Paste ready

- Project title: Friday Agent
- Repo link: https://github.com/maneshdev-cloud/friday-agent
- Demo video link: (add after MJ records it)
- Team: Manesh Jadhav, solo
- Track: AI Voice Agent, clinic appointment booking

## Short description (paste into the form)

Friday Agent is a clinic voice agent that books appointments in Hinglish. Friday is the back brain: Friday decides what the agent says, how it thinks, and what rules it follows. Gemini is the live engine that speaks on the call. The browser does speech to text and text to speech. The agent greets the caller, checks real free slots, reads back the doctor, date, time, name, and phone, waits for a clear yes, then books. It says Booking verified only after a real receipt with db_verified true in the database. It never invents a slot and never claims a booking that did not happen.

## Tech (for the form, if it asks)

- Backend: FastAPI, Python, SQLite
- Brain: Friday system prompt, full conversation flow, truthfulness rules
- Engine: Gemini gemini-3.5-flash-lite
- Voice: browser Web Speech API, Chrome, mic
- Frontend: live transcript, status line driven only by real events, booking panel with receipt only on db_verified true

## Checklist before you hit submit

1. Demo video recorded in real mode, following DEMO_NOTES.md in the repo. Receipt id readable on video.
2. Demo video link pasted above.
3. Repo link pasted above.
4. The demo slot (Dr Sharma, Sat 5 Dec 2026, 10:00) is the one in the video.
5. Submit before 23:59 IST Fri 4 Dec 2026. The organisers share the link before midnight. MJ sends the link as soon as it arrives.

## If the link has not arrived yet

Do not guess a portal URL. Wait for the organisers link. MJ will send it as soon as they share it. The agent and the demo are ready before the link arrives, so the only step left when it lands is pasting the repo link and the video link and submitting.
