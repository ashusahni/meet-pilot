"""
doc_gen.py — Meeting-to-Document Generator.
Trigger: major DECISION detected by decision detector.
LLM: Gemini (quality). Latency target: 10-30 seconds.
"""

import uuid

from backend.llm_router import route_to_llm

DOC_PROMPT = """Generate a structured project brief from this meeting discussion.

Sections (use markdown headers):
# Project Overview
# Team and Roles
# Budget
# Timeline
# Key Requirements
# Open Questions
# Next Steps

Rules:
- Use actual details from the meeting
- Flag any information that seems incomplete with [TBD]
- Professional, concise language
- Under 400 words total"""


async def generate_document(decision_text: str, meeting_context: str, meeting_name: str) -> dict:
    """Generate a project brief from a meeting decision."""
    prompt = f"""Meeting: {meeting_name}
Decision: {decision_text}
Meeting Context: {meeting_context[:800]}

Generate the project brief."""

    result = await route_to_llm("document_generator", prompt, DOC_PROMPT, max_tokens=600)

    doc_id = str(uuid.uuid4())[:8]

    return {
        "type": "automation",
        "action": "doc_generated",
        "id": doc_id,
        "title": f"Project Brief — {decision_text[:50]}",
        "content": result.strip() if result else "Document generation failed.",
    }
