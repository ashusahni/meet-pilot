"""
ghost_mode.py — Ghost Mode: step away, come back caught up.
Trigger: ghost_toggle WebSocket message.
LLM: Groq (fast). Latency target: 2-3 seconds.
"""

from backend.llm_router import route_to_llm
from backend.context_engine import ContextEngine

CATCHUP_PROMPT = """You are summarizing what happened in a meeting while the user was away.

Given the transcript segment, provide EXACTLY this format:
SUMMARY: (2-3 sentence summary of what was discussed)
DECISIONS: (any decisions made, or "None")
SAY THIS TO RE-ENTER: (one natural sentence the user can say to rejoin smoothly)

Rules:
- Total output under 100 words
- Re-entry line should sound natural, not robotic
- If no decisions were made, say "No major decisions"
"""


async def generate_catchup(missed_text: str, context_engine: ContextEngine) -> dict:
    """
    Generate catch-up card after ghost mode deactivation.
    missed_text: transcript text from the missed segment.
    """
    # If missed segment is very long (>2000 tokens), compress first
    estimated_tokens = len(missed_text) // 4
    if estimated_tokens > 2000:
        # Stage 1: ultra-brief compression
        compressed = await route_to_llm(
            "ghost_mode",
            f"Compress this meeting segment into 3-4 key bullet points (under 100 words):\n\n{missed_text}",
            max_tokens=150,
        )
        missed_text = compressed if compressed else missed_text[:4000]

    # Stage 2: generate catch-up card
    result = await route_to_llm(
        "ghost_mode",
        f"MISSED SEGMENT:\n{missed_text}",
        CATCHUP_PROMPT,
        max_tokens=200,
    )

    # Parse the result
    summary = ""
    decisions = ""
    reentry_line = ""

    if result:
        lines = result.strip().split("\n")
        for line in lines:
            line = line.strip()
            if line.upper().startswith("SUMMARY:"):
                summary = line.split(":", 1)[1].strip()
            elif line.upper().startswith("DECISIONS:"):
                decisions = line.split(":", 1)[1].strip()
            elif line.upper().startswith("SAY THIS"):
                reentry_line = line.split(":", 1)[1].strip()

        # Fallback if parsing fails
        if not summary:
            summary = result.strip()

    return {
        "type": "ghost_catchup",
        "summary": summary,
        "decisions": decisions or "No major decisions",
        "reentry_line": reentry_line or "That's a great point — I think we should also consider the timeline implications.",
    }


def check_name_mention(text: str, user_name: str) -> dict | None:
    """Check if user's name was mentioned during ghost mode."""
    if user_name.lower() in text.lower():
        return {
            "type": "ghost_name_mention",
            "message": f"Your name was mentioned: \"{text[:100]}...\"",
        }
    return None
