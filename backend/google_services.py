"""
google_services.py — Gmail + Google Calendar OAuth 2.0 authentication.

Pre-requisites (one-time setup):
1. Go to https://console.cloud.google.com
2. Enable Gmail API + Google Calendar API
3. Create OAuth 2.0 credentials (Desktop App type)
4. Download credentials JSON → rename to credentials.json → place in project root
5. Run this module once: python -m backend.google_services
   A browser tab opens → log in → token.pickle is saved for future runs.

Scopes:
  gmail.send        — send emails from authenticated account
  calendar.events   — create/read calendar events
"""

import asyncio
import base64
import os
import pickle
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from typing import Optional, Tuple

from backend.config import (
    GOOGLE_CREDENTIALS_FILE,
    GOOGLE_TOKEN_FILE,
    GOOGLE_TIMEZONE,
)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
]


def get_google_services():
    """
    Authenticate with Google OAuth 2.0 and return (gmail_service, calendar_service).
    Uses cached token.pickle on subsequent runs — no browser needed after first auth.
    Raises RuntimeError if credentials.json is missing.
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not os.path.exists(GOOGLE_CREDENTIALS_FILE):
        raise RuntimeError(
            f"credentials.json not found at '{GOOGLE_CREDENTIALS_FILE}'.\n"
            "Download it from Google Cloud Console (OAuth 2.0 Desktop App) and "
            "place it in the project root."
        )

    creds: Optional[Credentials] = None

    # Load cached token
    if os.path.exists(GOOGLE_TOKEN_FILE):
        with open(GOOGLE_TOKEN_FILE, "rb") as f:
            creds = pickle.load(f)

    # Refresh or run OAuth flow
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("[Google] Refreshing access token...")
            creds.refresh(Request())
        else:
            print("[Google] Starting OAuth flow — browser will open...")
            flow = InstalledAppFlow.from_client_secrets_file(
                GOOGLE_CREDENTIALS_FILE, SCOPES
            )
            creds = flow.run_local_server(port=0)

        with open(GOOGLE_TOKEN_FILE, "wb") as f:
            pickle.dump(creds, f)
        print(f"[Google] Token saved to {GOOGLE_TOKEN_FILE}")

    gmail_service = build("gmail", "v1", credentials=creds)
    calendar_service = build("calendar", "v3", credentials=creds)
    print("[Google] Gmail + Calendar services ready.")
    return gmail_service, calendar_service


# ===== GMAIL: SEND EMAIL =====

async def send_real_email(
    gmail_service,
    to_email: str,
    subject: str,
    body: str,
) -> dict:
    """
    Send an email via Gmail API. Returns dict with success/error info.
    Runs the blocking API call in a thread to not block the event loop.
    """

    def _send():
        message = MIMEText(body, "plain")
        message["to"] = to_email
        message["subject"] = subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        return (
            gmail_service.users()
            .messages()
            .send(userId="me", body={"raw": raw})
            .execute()
        )

    try:
        sent = await asyncio.to_thread(_send)
        msg_id = sent.get("id", "unknown")
        print(f"[Gmail] Email sent to {to_email}. Message ID: {msg_id}")
        return {"success": True, "message_id": msg_id, "recipient": to_email}
    except Exception as e:
        print(f"[Gmail] Error sending to {to_email}: {e}")
        return {"success": False, "error": str(e), "recipient": to_email}


# ===== GOOGLE CALENDAR: CREATE FOCUS BLOCK =====

async def create_real_calendar_block(
    calendar_service,
    task: str,
    duration_hours: float,
) -> dict:
    """
    Find the next free slot (9 AM – 6 PM, Mon–Fri, next 5 business days)
    and create a 'Focus Time' calendar event.
    Returns dict with task, blocked_slot, event_link.
    """
    import pytz

    tz = pytz.timezone(GOOGLE_TIMEZONE)
    now = datetime.now(tz)

    def _find_and_create() -> dict:
        for day_offset in range(1, 8):
            check_date = now + timedelta(days=day_offset)
            if check_date.weekday() >= 5:  # skip weekends
                continue

            for hour in range(9, 18):
                start_time = check_date.replace(
                    hour=hour, minute=0, second=0, microsecond=0
                )
                end_time = start_time + timedelta(hours=duration_hours)

                if end_time.hour > 18:
                    continue

                # Check if slot is free
                events_result = (
                    calendar_service.events()
                    .list(
                        calendarId="primary",
                        timeMin=start_time.isoformat(),
                        timeMax=end_time.isoformat(),
                        singleEvents=True,
                    )
                    .execute()
                )

                if events_result.get("items"):
                    continue  # slot busy

                # Create the event
                event_body = {
                    "summary": f"Focus Time: {task}",
                    "description": (
                        f"Auto-blocked by MeetPilot.\n"
                        f"Task: {task}\n"
                        f"Estimated duration: {duration_hours:.1f} hours"
                    ),
                    "start": {
                        "dateTime": start_time.isoformat(),
                        "timeZone": GOOGLE_TIMEZONE,
                    },
                    "end": {
                        "dateTime": end_time.isoformat(),
                        "timeZone": GOOGLE_TIMEZONE,
                    },
                    "reminders": {
                        "useDefault": False,
                        "overrides": [{"method": "popup", "minutes": 10}],
                    },
                    "colorId": "11",  # tomato/red for focus blocks
                }

                created = (
                    calendar_service.events()
                    .insert(calendarId="primary", body=event_body)
                    .execute()
                )

                day_str = check_date.strftime("%A")
                slot_str = (
                    f"{day_str} {start_time.strftime('%I:%M %p')} – "
                    f"{end_time.strftime('%I:%M %p')}"
                )
                print(f"[Calendar] Blocked: {task} → {slot_str}")
                return {
                    "success": True,
                    "task": task,
                    "blocked_slot": slot_str,
                    "event_id": created.get("id"),
                    "event_link": created.get("htmlLink", ""),
                }

        return {
            "success": False,
            "task": task,
            "blocked_slot": "No free slot found in next 5 business days",
            "event_id": None,
            "event_link": "",
        }

    try:
        return await asyncio.to_thread(_find_and_create)
    except Exception as e:
        print(f"[Calendar] Error creating event: {e}")
        return {
            "success": False,
            "task": task,
            "blocked_slot": f"Error: {e}",
            "event_id": None,
            "event_link": "",
        }


# ===== STANDALONE TEST =====
if __name__ == "__main__":
    print("Testing Google OAuth setup...")
    gmail, calendar = get_google_services()
    print("Success! Gmail and Calendar services are authenticated.")
    print("You can now set ENABLE_REAL_EMAIL=true and ENABLE_REAL_CALENDAR=true in .env")
