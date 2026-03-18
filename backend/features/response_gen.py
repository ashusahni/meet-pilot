"""
response_gen.py — Professional Response Generator.
Trigger: question detected in transcript OR user sends quick_input.
LLM: Groq (fast). Latency target: 1-2 seconds.

Phase 1 extension: make responses campaign-aware by swapping the
system prompt based on the active campaign type, while preserving
the existing response shape (a numbered list of suggestions).
"""

from typing import Any, Dict, Optional
import json

from backend.llm_router import route_to_llm
from backend.campaigns.campaign_context import build_campaign_system_prompt

# Keywords that signal someone is asking for input
QUESTION_TRIGGERS = [
    "what do you think",
    "your opinion",
    "how should we",
    "any thoughts",
    "your take",
    "do you agree",
    "what would you suggest",
    "should we",
]


def is_question(text: str) -> bool:
    """Check if transcript text contains a question directed at the user."""
    text_lower = text.lower()
    if text_lower.strip().endswith("?"):
        return True
    return any(trigger in text_lower for trigger in QUESTION_TRIGGERS)


def _normalize_text(text: Any) -> str:
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    return text.strip().lower()


def _infer_meeting_goal(campaign: Optional[Dict[str, Any]]) -> str:
    """
    Infer a human-ish "meeting goal" string from available campaign data.

    We don't currently have an explicit meeting_goal field coming from the UI,
    so we infer from:
    - campaign.meta_fields (meeting_goal/primary_objective/etc.)
    - campaign.name (often the meeting name entered by the user)
    - campaign.campaign_type (as a fallback)
    """
    if not campaign:
        return ""

    meta = campaign.get("meta_fields") or {}
    if not isinstance(meta, dict):
        meta = {}

    for key in ("meeting_goal", "primary_objective", "objective", "goal"):
        val = meta.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if val is not None and not isinstance(val, (dict, list)):
            val_str = str(val).strip()
            if val_str:
                return val_str

    # Fall back to campaign name (often what user types into Meeting name).
    name = campaign.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()

    return campaign.get("campaign_type", "") or ""


def get_default_tones(campaign: Optional[Dict[str, Any]]) -> list[str]:
    """
    Default tone trio used when user hasn't manually selected a tone (auto mode).

    Auto decision uses:
    - campaign_type (e.g. sales_call, job_interview_candidate)
    - inferred meeting_goal (from meta_fields + campaign.name)

    Important: these tone labels are used as exact strings in the LLM prompt.
    """
    if not campaign:
        return ["Professional", "Friendly", "Concise"]

    c_type = _normalize_text(campaign.get("campaign_type"))
    meeting_goal = _normalize_text(_infer_meeting_goal(campaign))

    meta = campaign.get("meta_fields") or {}
    if not isinstance(meta, dict):
        meta = {}

    response_style = _normalize_text(meta.get("response_style"))

    goal_has_sales = "sales" in meeting_goal or c_type == "sales_call"
    goal_has_team_sync = (
        "team sync" in meeting_goal
        or "standup" in meeting_goal
        or ("sync" in meeting_goal and "campaign" not in meeting_goal)
    )
    goal_has_recruiting = (
        "recruit" in meeting_goal
        or "hiring" in meeting_goal
        or "interview" in meeting_goal
        or c_type == "job_interview_candidate"
    )
    goal_has_formal = "formal" in meeting_goal or response_style == "formal"
    goal_has_negotiation = (
        c_type == "negotiation"
        or "negot" in meeting_goal
        or "favorable terms" in meeting_goal
        or "walk away" in meeting_goal
        or "batna" in meeting_goal
        or "concession" in meeting_goal
        or "terms" in meeting_goal
    )
    goal_has_professional_meeting = (
        "professional" in meeting_goal
        or "meeting" in meeting_goal
        or response_style == "executive"
    )

    # Custom campaigns can explicitly steer goal/intent via response_style.
    # Avoid overriding real campaign types like `negotiation`.
    if c_type == "custom" and response_style and ("collab" in response_style or "collabor" in response_style):
        goal_has_team_sync = True
        goal_has_professional_meeting = False

    if goal_has_sales:
        return ["Persuasive", "Confident", "Professional"]

    if goal_has_team_sync:
        return ["Collaborative", "Friendly", "Diplomatic"]

    if goal_has_recruiting:
        return ["Formal", "Analytical", "Friendly"]

    if goal_has_negotiation:
        # Negotiation: three complementary angles.
        return ["Collaborative", "Competitive", "Compromise"]

    if goal_has_formal or goal_has_professional_meeting:
        return ["Formal", "Professional", "Concise"]

    # Legacy fallbacks
    if "exec" in meeting_goal:
        return ["Strategic", "Concise", "Professional"]
    if "medical" in meeting_goal:
        return ["Professional", "Analytical", "Diplomatic"]

    return ["Professional", "Friendly", "Concise"]

async def generate_responses(
    context: str,
    quick_input: str = "",
    campaign: Optional[Dict[str, Any]] = None,
    target_tone: Optional[str] = None
) -> dict:
    """
    Generate 2-3 professional response options.

    - context: from context_engine.get_context_for_response_gen()
    - quick_input: optional raw thought from user
    - campaign: optional active campaign dict
    - target_tone: specific tone to generate
    """
    tones = [target_tone] * 3 if target_tone and target_tone != "All" else get_default_tones(campaign)

    prompt = f"MEETING CONTEXT:\n{context}"
    if quick_input:
        prompt += (
            "\n\nUSER'S RAW THOUGHT (turn this into professional responses):\n"
            f"{quick_input}"
        )
    else:
        prompt += "\n\nA question was just asked. Generate response options."

    system_prompt = build_campaign_system_prompt(campaign)
    system_prompt += f"""

Tone styles required (Generate exactly 3 responses, one for each tone):
Response 1: {tones[0]}
Response 2: {tones[1]}
Response 3: {tones[2]}

Campaign context: {campaign.get('campaign_type', 'None') if campaign else 'None'}

Ensure EACH response strictly reflects its assigned tone and includes the EXACT corresponding tone label.
OUTPUT FORMAT Requirements: YOU MUST RESPOND IN PURE JSON ONLY. NO MARKDOWN, NO ```json.
{{
    "responses": [
        {{ "text": "...", "tone": "{tones[0]}" }},
        {{ "text": "...", "tone": "{tones[1]}" }},
        {{ "text": "...", "tone": "{tones[2]}" }}
    ]
}}
"""

    result = await route_to_llm(
        "response_generator",
        prompt,
        system_prompt,
        max_tokens=300, # Increased for JSON structure
    )

    options = []
    try:
        if result:
            cleaned = result.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
                cleaned = cleaned.rsplit("```", 1)[0]
            parsed = json.loads(cleaned)
            options = parsed.get("responses", [])
    except Exception as e:
        print(f"[RESPONSE GEN] JSON Parse Error: {e} -> Raw: {result}")
        options = []

    if not options and result:
        # Fallback if LLM failed JSON formatting
        options = [{"text": result, "tone": tones[0]}]

    return {
        "type": "ai_response",
        "feature": "response_gen",
        "options": options if options else [{"text": "Could not generate responses.", "tone": tones[0]}],
        "triggered_by": "quick_input" if quick_input else "question_detected",
    }

