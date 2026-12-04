"""Gemini client for the VeriDesk voice agent.

Model comes from env GEMINI_MODEL (default gemini-3.5-flash-lite). The key
comes from env GEMINI_API_KEY and is never hardcoded and never written to
any file. Every LLM call has a 10 second timeout.

Mock mode (env MOCK_LLM=true) returns scripted replies that follow the
demo script, so the full flow can be tested with no Gemini key. In real
mode with no key set, the client raises a clear error naming
GEMINI_API_KEY and never fakes a reply.
"""

from __future__ import annotations

import asyncio
import os
import re
import warnings

from brain import BASE_INSTRUCTIONS

DEFAULT_MODEL = "gemini-3.5-flash-lite"
LLM_TIMEOUT_S = 10.0


def get_model_name():
    return os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def is_mock_mode():
    return os.getenv("MOCK_LLM", "false").strip().lower() in ("1", "true", "yes", "on")


def is_preemptive_generation_enabled():
    """PREEMPTIVE_GENERATION toggle, default false to save Gemini requests."""
    return os.getenv("PREEMPTIVE_GENERATION", "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def has_api_key():
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


class LLMError(Exception):
    pass


class GeminiClient:
    def __init__(self, model=None, api_key=None, mock=None, timeout_s=LLM_TIMEOUT_S):
        self.model_name = model or get_model_name()
        self.mock = is_mock_mode() if mock is None else bool(mock)
        self.timeout_s = timeout_s
        self._model = None
        if self.mock:
            return
        key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
        if not key:
            raise ValueError(
                "GEMINI_API_KEY is not set. Set GEMINI_API_KEY in the environment "
                "or in backend .env, or run with MOCK_LLM=true to test without a key."
            )
        self._api_key = key

    def _load_model(self):
        if self._model is not None:
            return self._model
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import google.generativeai as genai

            genai.configure(api_key=self._api_key)
            self._model = genai.GenerativeModel(
                self.model_name,
                system_instruction=BASE_INSTRUCTIONS,
                generation_config={"temperature": 0.3},
            )
        return self._model

    @staticmethod
    def _transcript_text(history, user_text):
        lines = []
        for turn in history or []:
            role = turn.get("role", "")
            who = "Caller" if role in ("caller", "user") else "Agent"
            lines.append(f"{who}: {turn.get('text', '')}")
        if user_text:
            lines.append(f"Caller: {user_text}")
        return "\n".join(lines)

    def _mock_reply(self, history, user_text, tool_context):
        ctx = tool_context or ""
        text = (user_text or "").lower()

        if "RECEIPT_OK" in ctx:
            booking_id = _field(ctx, "booking_id") or ""
            doctor = _field(ctx, "doctor") or "Dr Sharma"
            day = _field(ctx, "date") or "kal"
            slot = _field(ctx, "time") or "10 baje"
            return (
                f"Booking verified. Aapki appointment {day} subah {slot} "
                f"{doctor} se confirm hai. Booking id {booking_id}. Dhanyavaad!"
            )
        if "BOOKED_ALREADY" in ctx:
            return "Dhanyavaad! Aur kuch chahiye? Nahi to aapka din shubh ho."
        if "RECEIPT_FAIL" in ctx:
            return (
                "Maaf kijiye, booking abhi nahi ho payi. "
                "Kya main dobara try karoon, ya clinic ke liye ek message le loon?"
            )
        if "READBACK" in ctx:
            doctor = _field(ctx, "doctor") or ""
            day = _field(ctx, "date") or ""
            slot = _field(ctx, "time") or ""
            name = _field(ctx, "name") or ""
            phone = _field(ctx, "phone") or ""
            return (
                f"Confirm kar leti hoon. {day}, {slot}, {doctor}, "
                f"naam {name}, number {phone}. Ye sahi hai?"
            )
        if "SLOTS_OK" in ctx:
            doctor = _field(ctx, "doctor") or "Dr Sharma"
            slots = _field(ctx, "slots") or ""
            first = slots.split(",")[0].strip() if slots else ""
            if first:
                return (
                    f"{doctor} {first} baje free hain. "
                    "Aapka naam aur phone number bata dijiye."
                )
            return f"{doctor} ke slots abhi nahi mile. Koi aur time try karein?"
        if "SLOTS_EMPTY" in ctx:
            return (
                "Maaf kijiye, us time par koi slot free nahi hai. "
                "Kya main aapko nazdeek ka free slot bataoon?"
            )
        if "WAITING" in ctx:
            return "One moment, I am checking."
        if any(w in text for w in ("hello", "namaste", "hi", "appointment", "doctor")) and not history:
            return "Namaste, main aapki kya madad kar sakti hoon?"
        if "sharma" in text or "patel" in text or "iyer" in text:
            return "Ek moment, main availability check kar rahi hoon."
        if "thank" in text or "dhanyavaad" in text or "shukriya" in text:
            return "Aur kuch chahiye? Nahi to aapka din shubh ho."
        if text.strip():
            return "Namaste, kis doctor se milna hai, aur kis time?"
        return "Namaste, main aapki kya madad kar sakti hoon?"

    def _real_reply_sync(self, history, user_text, tool_context):
        model = self._load_model()
        prompt = self._transcript_text(history, user_text)
        if tool_context:
            prompt += f"\n\n[Tool result, use only these facts]\n{tool_context}"
        prompt += "\n\nReply as the agent in Hinglish, one or two short sentences."
        try:
            response = model.generate_content(prompt)
        except Exception as exc:
            raise LLMError(f"Gemini call failed: {exc}") from exc
        text = ""
        try:
            text = (response.text or "").strip()
        except Exception:
            text = ""
        if not text:
            raise LLMError("Gemini returned an empty reply.")
        return text

    async def generate(self, history, user_text, tool_context=None):
        """One LLM turn with a 10 second timeout. Raises TimeoutError on timeout."""
        if self.mock:
            return self._mock_reply(history, user_text, tool_context)
        return await asyncio.wait_for(
            asyncio.to_thread(self._real_reply_sync, history, user_text, tool_context),
            timeout=self.timeout_s,
        )

    async def generate_with_retry(self, history, user_text, tool_context=None):
        """Generate once, retry once after a timeout. Never invents an answer.

        Returns (reply, timed_out_once). Raises TimeoutError if both tries time out.
        """
        try:
            reply = await self.generate(history, user_text, tool_context)
            return reply, False
        except asyncio.TimeoutError:
            reply = await self.generate(history, user_text, tool_context)
            return reply, True

    def start_preemptive(self, history, user_text, tool_context=None):
        """Start the next answer early when PREEMPTIVE_GENERATION is true.

        Returns an asyncio Task, or None when the toggle is off. The caller
        still waits for the real tool result before speaking anything.
        """
        if not is_preemptive_generation_enabled():
            return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        return loop.create_task(self.generate(history, user_text, tool_context))


def _field(ctx, name):
    match = re.search(rf"{re.escape(name)}=([^;]+)", ctx)
    return match.group(1).strip() if match else ""
