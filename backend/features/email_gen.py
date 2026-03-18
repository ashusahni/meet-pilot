"""
email_gen.py — Decision Detector + Email Generator.

Decision Detector: classifies every chunk (Groq, background task).
Email Generator: drafts personalized emails on TASK_ASSIGNMENT.
Email Sender: sends real emails via Gmail API when user clicks Send (feature-flagged).

Email drafts are stored in memory by email_id so the user can confirm-then-send.
"""

import json
import uuid
import time
import difflib
from backend.llm_router import route_to_llm
from backend.config import PARTICIPANTS, ENABLE_REAL_EMAIL

DETECTOR_PROMPT = """Analyze the CURRENT SENTENCE (using RECENT CONTEXT for clarification) and classify it as ONE of:
- GENERAL_DISCUSSION
- DECISION
- TASK_ASSIGNMENT
- QUESTION

If TASK_ASSIGNMENT, extract: task, assignee, deadline (use context to resolve what the task is if vague).
If DECISION, extract: what was decided (use context to resolve details if vague).

Respond in JSON ONLY, no other text:
{"classification": "...", "task": "...", "assignee": "...", "deadline": "...", "decision": "..."}"""

EMAIL_PROMPT = """Draft a personalized follow-up email after a meeting.

Rules:
- Professional but friendly tone
- Include their specific action items and deadlines
- Keep under 150 words
- Include a clear subject line on the first line as "Subject: ..."
- Start the email body with "Hi [name],"
"""

# ===== IN-MEMORY DRAFT STORE =====
# Stores pending email drafts so user can confirm → send
# { email_id: {recipient, email, subject, body, task, deadline} }
_email_drafts: dict[str, dict] = {}


def get_email_draft(email_id: str) -> dict | None:
    """Retrieve a stored email draft by ID."""
    return _email_drafts.get(email_id)


# ===== DECISION DETECTOR =====

async def detect_decision(text: str, recent_context: str = "") -> dict | None:
    """
    Classify a transcript chunk with context. Returns structured dict or None.
    Only returns on DECISION or TASK_ASSIGNMENT.
    """
    if len(text) < 15:
        return None

    # ADVANCED HEURISTIC PRE-FILTER:
    # Do not trigger the LLM blindly on every sentence. Only route to LLM if
    # the text contains common keywords indicating a task or decision.
    text_lower = text.lower()
    keywords = [
        "decide", "decision", "agreed", "let's go with", "approved", "finalized", "settled on",
        "going forward", "we will", "we're going to", "plan is",
        "can you", "could you", "will you", "please", "make sure", "need you to", "we need to",
        "action item", "follow up", "assign", "take care of", "look into", "handle",
        "deadline", "by tomorrow", "by next", "by end of", "due",
        "schedule", "send me", "draft", "create", "reach out to", "I will", "I'll"
    ]
    if not any(kw in text_lower for kw in keywords):
        return None

    prompt = f"RECENT CONTEXT:\n{recent_context}\n\nCURRENT SENTENCE:\n{text}" if recent_context else f"TEXT: {text}"
    result = await route_to_llm(
        "decision_detector", prompt, DETECTOR_PROMPT, max_tokens=150
    )

    if not result:
        return None

    try:
        cleaned = result.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
            cleaned = cleaned.rsplit("```", 1)[0]
        parsed = json.loads(cleaned)

        classification = parsed.get("classification", "GENERAL_DISCUSSION")
        if classification in ("DECISION", "TASK_ASSIGNMENT"):
            return {
                "classification": classification,
                "task": parsed.get("task", ""),
                "assignee": parsed.get("assignee", ""),
                "deadline": parsed.get("deadline", ""),
                "decision": parsed.get("decision", ""),
                "source_text": text[:200],
            }
    except (json.JSONDecodeError, KeyError):
        pass

    return None


# ===== EMAIL GENERATOR =====

_last_email_time = 0

def find_similar_draft(task_text: str, assignee: str) -> str | None:
    for email_id, draft in _email_drafts.items():
        if draft["recipient"].lower() == assignee.lower():
            sim = difflib.SequenceMatcher(None, task_text.lower(), draft.get("task", "").lower()).ratio()
            if sim > 0.85:
                return email_id
    return None

async def generate_email(
    assignee: str, task: str, deadline: str, meeting_context: str
) -> dict | None:
    """
    Generate a personalized follow-up email draft for a task assignee.
    Stores the draft in _email_drafts with a UUID so the user can send it later.
    """
    global _last_email_time
    now = time.time()
    email_address = PARTICIPANTS.get(assignee, f"{assignee.lower()}@example.com")

    similar_id = find_similar_draft(task, assignee)
    
    if not similar_id and (now - _last_email_time < 300):
        # Enforce 5 minute cooldown only if it's a completely new draft
        return None

    prompt = f"""Recipient: {assignee} ({email_address})
Task: {task}
Deadline: {deadline if deadline else 'Not specified'}
Meeting Context: {meeting_context[:500]}

Draft the follow-up email."""

    result = await route_to_llm("email_generator", prompt, EMAIL_PROMPT, max_tokens=300)

    # Parse subject line
    subject = "Meeting Follow-up"
    body = result if result else ""
    if body.startswith("Subject:"):
        lines = body.split("\n", 1)
        subject = lines[0].replace("Subject:", "").strip()
        body = lines[1].strip() if len(lines) > 1 else ""

    if similar_id:
        draft = _email_drafts[similar_id]
        draft["subject"] = subject
        draft["body"] = body
        draft["task"] = task
        if deadline:
            draft["deadline"] = deadline
        return {
            "type": "automation",
            "action": "email_drafted",
            "updated_existing": True,
            **draft,
        }
    
    _last_email_time = now

    # Store draft for later send
    email_id = str(uuid.uuid4())[:8]
    draft = {
        "id": email_id,
        "email_id": email_id,
        "recipient": assignee,
        "email": email_address,
        "subject": subject,
        "body": body,
        "task": task,
        "deadline": deadline,
    }
    _email_drafts[email_id] = draft

    return {
        "type": "automation",
        "action": "email_drafted",
        **draft,
    }


# ===== EMAIL SENDER (real Gmail or simulated) =====

async def send_email_by_id(email_id: str, gmail_service=None) -> dict:
    """
    Send a stored draft email. Uses Gmail API if ENABLE_REAL_EMAIL and service provided.
    Returns a WebSocket message dict for broadcast.
    """
    draft = _email_drafts.get(email_id)
    if not draft:
        return {
            "type": "email_sent",
            "email_id": email_id,
            "error": "Draft not found — may have been cleared.",
        }

    if ENABLE_REAL_EMAIL and gmail_service is not None:
        from backend.google_services import send_real_email
        result = await send_real_email(
            gmail_service,
            draft["email"],
            draft["subject"],
            draft["body"],
        )
        if result["success"]:
            # Remove draft from store after successful send
            _email_drafts.pop(email_id, None)
            return {
                "type": "email_sent",
                "email_id": email_id,
                "recipient": draft["email"],
                "subject": draft["subject"],
                "message_id": result["message_id"],
            }
        else:
            return {
                "type": "email_sent",
                "email_id": email_id,
                "error": result["error"],
            }
    else:
        # Simulated send
        _email_drafts.pop(email_id, None)
        return {
            "type": "email_sent",
            "email_id": email_id,
            "recipient": draft["email"],
            "subject": draft["subject"],
            "message_id": "simulated",
        }
