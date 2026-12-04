"""11 second stuck tool watcher.

If a tool call runs longer than 11 seconds, the watcher reconciles by
idempotency key, creates a callback ticket, and returns an escalation
event. The caller is told the truth: the system is taking time, a ticket
was raised, and the clinic will call back. A booking is never claimed.
"""

from __future__ import annotations

import asyncio
import time

import store
import tools

WATCHER_TIMEOUT_S = 11.0


def reconcile_and_raise_ticket(idempotency_key, reason, db_path=None):
    """Check the database, then raise a callback ticket. Returns the event."""
    status = tools.get_operation_status(idempotency_key, db_path=db_path) if idempotency_key else None
    committed = bool(status and status.get("committed"))
    detail = (
        "Booking already saved in the database."
        if committed
        else "No booking found in the database yet."
    )
    ticket = store.create_callback_ticket(
        idempotency_key,
        reason,
        detail,
        db_path=db_path,
    )
    return {
        "type": "escalation",
        "event": "callback_raised",
        "ticket_id": ticket["ticket_id"],
        "idempotency_key": idempotency_key or "",
        "reason": reason,
        "committed": committed,
        "reconciled": True,
        "db_verified": committed,
        "booking_id": (status or {}).get("booking_id"),
        "message": "The system is taking time. I have raised a ticket and the clinic will call you back.",
    }


def call_with_watcher(func, *, timeout_s=WATCHER_TIMEOUT_S, idempotency_key=None,
                      reason="Tool call stuck for more than 11 seconds", db_path=None):
    """Run a sync tool function with the 11 second watcher.

    Returns the tool result on time, or an escalation dict when stuck.
    The escalation dict always has ok False and db_verified False unless
    reconciliation proves the booking actually committed.
    """
    started = time.monotonic()
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(func)
        try:
            return future.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError:
            elapsed = round(time.monotonic() - started, 1)
            event = reconcile_and_raise_ticket(
                idempotency_key,
                f"{reason} after {elapsed} seconds",
                db_path=db_path,
            )
            event["ok"] = False
            if not event.get("committed"):
                event["db_verified"] = False
            event["error"] = "TOOL_TIMEOUT"
            return event


async def call_with_watcher_async(func, *, timeout_s=WATCHER_TIMEOUT_S,
                                  idempotency_key=None,
                                  reason="Tool call stuck for more than 11 seconds",
                                  db_path=None):
    """Async version for the WebSocket call loop."""
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(func), timeout=timeout_s
        )
    except asyncio.TimeoutError:
        event = await asyncio.to_thread(
            reconcile_and_raise_ticket, idempotency_key, reason, db_path
        )
        event["ok"] = False
        if not event.get("committed"):
            event["db_verified"] = False
        event["error"] = "TOOL_TIMEOUT"
        return event
