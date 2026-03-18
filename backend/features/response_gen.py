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


def get_default_tones(campaign: Optional[Dict[str, Any]]) -> list[str]:
    if not campaign:
        return ["Professional", "Friendly", "Concise"]
    
    c_type = campaign.get("campaign_type", "")
    name = campaign.get("name", "").lower()
    
    if c_type == "sales_call" or "sales" in name:
        return ["Persuasive", "Confident", "Professional"]
    if "recruit" in name or "interview" in c_type:
        return ["Professional", "Analytical", "Friendly"]
    if "exec" in name:
        return ["Strategic", "Concise", "Professional"]
    if "medical" in name:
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

