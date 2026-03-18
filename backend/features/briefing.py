"""
briefing.py — Pre-Meeting Auto-Briefing.
Trigger: before meeting starts (REST API call).
LLM: Gemini (quality). Can be pre-generated and cached.
"""

from backend.llm_router import route_to_llm
from backend.vector_store import VectorStore

BRIEFING_PROMPT = """Generate a pre-meeting briefing card.

Format EXACTLY as:
MEETING: (meeting name)
LAST DISCUSSED: (summary of previous meeting on this topic)
ACTION ITEMS: (list pending items with status)
TALKING POINTS: (3-4 suggested talking points for this meeting)

Rules:
- Concise, scannable format
- Flag overdue items clearly
- Under 200 words total"""


async def generate_briefing(meeting_name: str, vector_store: VectorStore) -> dict:
    """Generate pre-meeting briefing from past meeting data."""
    past_meetings = vector_store.search_by_meeting_name(meeting_name, n_results=3)

    if not past_meetings:
        return {
            "type": "briefing",
            "meeting_name": meeting_name,
            "content": "No previous meetings found for this topic. This appears to be a new discussion.",
            "has_history": False,
        }

    context = ""
    for m in past_meetings:
        meta = m["metadata"]
        context += f"\nMeeting: {meta.get('meeting_name', 'Unknown')} ({meta.get('date', 'Unknown')})\n"
        context += f"Decisions: {meta.get('decisions', 'None')}\n"
        context += f"Owners: {meta.get('owners', 'None')}\n"
        context += f"Status: {meta.get('status', 'Unknown')}\n"
        context += f"Discussion: {m['text'][:200]}\n"

    prompt = f"Meeting Name: {meeting_name}\n\nPast Meeting Data:\n{context}\n\nGenerate the briefing."

    result = await route_to_llm("pre_meeting_briefing", prompt, BRIEFING_PROMPT, max_tokens=400)

    return {
        "type": "briefing",
        "meeting_name": meeting_name,
        "content": result.strip() if result else "Briefing generation failed.",
        "has_history": True,
        "past_meetings_found": len(past_meetings),
    }
