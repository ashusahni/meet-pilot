"""
auto_blocker.py — Calendar Auto-Blocker.

Trigger: TASK_ASSIGNMENT where assignee = current user.
Estimates task duration, then:
  - ENABLE_REAL_CALENDAR=true  → creates a real Google Calendar event
  - ENABLE_REAL_CALENDAR=false → returns a simulated slot (safe for demo)

Returns a WebSocket message dict for broadcast (including event_link when real).
"""

import uuid

from backend.config import TASK_TIME_ESTIMATES, ENABLE_REAL_CALENDAR


def estimate_task_duration(task_text: str) -> int:
    """Return estimated task duration in minutes based on keyword match."""
    task_lower = task_text.lower()
    for keyword, minutes in TASK_TIME_ESTIMATES.items():
        if keyword in task_lower:
            return minutes
    return TASK_TIME_ESTIMATES["default"]


async def block_calendar(
    task: str,
    assignee: str,
    _deadline: str = "",
    calendar_service=None,
) -> dict:
    """
    Block calendar time for a task.
    Uses real Google Calendar API if ENABLE_REAL_CALENDAR and service provided.
    """
    duration_minutes = estimate_task_duration(task)
    duration_hours = duration_minutes / 60

    if ENABLE_REAL_CALENDAR and calendar_service is not None:
        from backend.google_services import create_real_calendar_block
        result = await create_real_calendar_block(
            calendar_service, task, duration_hours
        )

        return {
            "type": "automation",
            "action": "calendar_blocked",
            "id": str(uuid.uuid4())[:8],
            "task": task,
            "assignee": assignee,
            "duration_minutes": duration_minutes,
            "blocked_time": result["blocked_slot"],
            "event_link": result.get("event_link", ""),
            "message": (
                f"Calendar blocked: {task} — {result['blocked_slot']} ({duration_hours:.1f}h)"
            ),
        }

    # Simulated fallback
    simulated_slot = (
        "Tuesday 2:00 PM – 4:00 PM" if duration_hours >= 2
        else "Wednesday 10:00 AM – 11:00 AM"
    )

    return {
        "type": "automation",
        "action": "calendar_blocked",
        "id": str(uuid.uuid4())[:8],
        "task": task,
        "assignee": assignee,
        "duration_minutes": duration_minutes,
        "blocked_time": simulated_slot,
        "event_link": "",
        "message": (
            f"Calendar blocked: {task} — {simulated_slot} ({duration_hours:.1f}h)"
        ),
    }
