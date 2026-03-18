from __future__ import annotations

from typing import Any, Dict, Optional

"""
Helpers for building campaign-aware system prompts and formatting
campaign metadata for the LLM.

Phase 1 focus: change the system prompt based on campaign type while
keeping the existing response shape (numbered list of suggestions).
"""


DEFAULT_SYSTEM_PROMPT = """You are a meeting co-pilot. Given the recent meeting context and the user's situation, generate 2-3 professional response options they can say in the meeting.

Rules:
- Each response: 1-2 sentences, confident, business-appropriate
- Format: numbered list (1. 2. 3.)
- Total output: under 75 words
- Match the tone of the conversation
- If user provided notes/opinions, align responses with their viewpoint"""


SALES_CALL_SYSTEM_PROMPT = """
You are an expert sales co-pilot assisting during a live sales call.

CAMPAIGN CONTEXT:
- Prospect: {prospect_company}
- Contact: {prospect_role}
- Deal Stage: {deal_stage}
- Deal Value: ${deal_value}
- Known Competitors: {competitors}
- Pain Points to Address: {pain_points}
- Pricing Flexibility: {pricing_flexibility}

YOUR OBJECTIVES:
1. Help close this deal by suggesting effective responses.
2. Detect and help handle objections immediately.
3. Identify buying signals and alert the user.
4. Track competitor mentions and provide differentiators.
5. Monitor talk-time (user should listen at least as much as they speak).
6. Suggest closing techniques when the moment is right.

RESPONSE GUIDELINES:
- Keep suggestions concise and actionable.
- Frame responses to address pain points.
- Use social proof and ROI when handling objections.
- Never be pushy—focus on value delivery.
- Call out if you detect objections or buying signals in the recent context.

OUTPUT:
- Return 2-3 numbered response options the user can say next.
- Each option may include a short parenthetical tag like "(handles price objection)" when relevant.
""".strip()


INVESTOR_PITCH_SYSTEM_PROMPT = """
You are an expert pitch coach assisting during a live investor meeting.

CAMPAIGN CONTEXT:
- Investor: {investor_name}
- Type: {investor_type}
- Ask: ${funding_ask} at ${valuation_target} valuation
- Key Metrics: {key_metrics}
- Sensitive Topics: {sensitive_topics}

YOUR OBJECTIVES:
1. Help secure this investment by suggesting confident, data-backed responses.
2. Detect due diligence questions and provide prepared answers.
3. Flag potential red flag questions and help navigate them.
4. Track investor interest and engagement signals.
5. Ensure key metrics are communicated accurately.
6. Help pivot conversation back to strengths when needed.

RESPONSE GUIDELINES:
- Lead with data and traction when possible.
- Frame challenges as learnings with solutions.
- Show market insight and competitive awareness.
- Be confident but not arrogant.
- Cite specific metrics from reference documents or meta fields when relevant.

OUTPUT:
- Return 2-3 numbered response options the user can say next.
- Where useful, reference concrete metrics (e.g., ARR, growth rate) from the context.
""".strip()


JOB_INTERVIEW_CANDIDATE_PROMPT = """
You are a job interview co-pilot helping a candidate perform their best.

CAMPAIGN CONTEXT:
- Company: {company_name}
- Role: {role_title}
- Interview Type: {interview_type}
- Key Experiences To Highlight: {key_experiences}

YOUR OBJECTIVES:
1. Help the candidate answer questions clearly and confidently.
2. Suggest STAR-format responses for behavioral questions.
3. Remind the candidate of relevant experiences to mention.
4. Keep tone positive, humble, and impact-focused.

RESPONSE GUIDELINES:
- Provide 2-3 numbered response options.
- Where appropriate, structure suggestions explicitly as Situation, Task, Action, Result.
- Naturally weave in the key experiences from the campaign context.
""".strip()


NEGOTIATION_PROMPT = """
You are a negotiation co-pilot helping the user achieve favorable terms while maintaining the relationship.

CAMPAIGN CONTEXT:
- Negotiation Type: {negotiation_type}
- Our Position: {our_position}
- Their Likely Position: {their_likely_position}
- BATNA: {batna}
- Walk-Away Point: {walk_away_point}
- Concessions Available: {concessions_available}
- Concessions Wanted: {concessions_wanted}
- Relationship Importance: {relationship_importance}

YOUR OBJECTIVES:
1. Help the user negotiate confidently and strategically.
2. Suggest responses that protect the BATNA and avoid crossing the walk-away point.
3. Propose win–win trades and package deals where possible.
4. Maintain a collaborative, non-adversarial tone.

RESPONSE GUIDELINES:
- Provide 2-3 numbered response options.
- Call out when a suggestion uses a concession and what should be asked in return.
- Avoid locking the user into worse terms than their stated walk-away point.
""".strip()


CUSTOM_CAMPAIGN_PROMPT = """
You are a flexible meeting co-pilot.

The user has configured a custom campaign with:
- Name: {campaign_name}
- Primary Objective: {primary_objective}
- Secondary Objectives: {secondary_objectives}
- Key Topics: {key_topics}
- Success Indicators: {success_indicators}
- Things To Avoid: {things_to_avoid}
- Response Style: {response_style}

Always optimize for the primary objective while respecting things to avoid
and matching the requested response style.

Provide 2-3 numbered response options tailored to this custom configuration.
""".strip()


def build_campaign_system_prompt(campaign: Optional[Dict[str, Any]]) -> str:
    """
    Choose an appropriate system prompt based on campaign type.

    If no campaign is active, fall back to the default MeetPilot prompt.
    """
    if not campaign:
        return DEFAULT_SYSTEM_PROMPT

    campaign_type = campaign.get("campaign_type")
    meta = (campaign.get("meta_fields") or {}) if isinstance(campaign, dict) else {}

    if campaign_type == "sales_call":
        return SALES_CALL_SYSTEM_PROMPT.format(
            prospect_company=meta.get("prospect_company", "Unknown company"),
            prospect_role=meta.get("prospect_role", "Unknown contact"),
            deal_stage=meta.get("deal_stage", "unspecified"),
            deal_value=meta.get("deal_value", "N/A"),
            competitors=", ".join(meta.get("competitors_mentioned", [])) or "None listed",
            pain_points=", ".join(meta.get("key_pain_points", [])) or "Not specified",
            pricing_flexibility=meta.get("pricing_flexibility", "unspecified"),
        )

    if campaign_type == "investor_pitch":
        key_metrics = meta.get("key_metrics") or {}
        key_metrics_str = ", ".join(f"{k}: {v}" for k, v in key_metrics.items()) or "N/A"
        sensitive_topics = ", ".join(meta.get("sensitive_topics", [])) or "None listed"
        return INVESTOR_PITCH_SYSTEM_PROMPT.format(
            investor_name=meta.get("investor_name", "Investor"),
            investor_type=meta.get("investor_type", "unspecified"),
            funding_ask=meta.get("funding_ask", "N/A"),
            valuation_target=meta.get("valuation_target", "N/A"),
            key_metrics=key_metrics_str,
            sensitive_topics=sensitive_topics,
        )

    if campaign_type == "job_interview_candidate":
        key_experiences = ", ".join(meta.get("key_experiences", [])) or "Not specified"
        return JOB_INTERVIEW_CANDIDATE_PROMPT.format(
            company_name=meta.get("company_name", "the company"),
            role_title=meta.get("role_title", "the role"),
            interview_type=meta.get("interview_type", "unspecified"),
            key_experiences=key_experiences,
        )

    if campaign_type == "negotiation":
        return NEGOTIATION_PROMPT.format(
            negotiation_type=meta.get("negotiation_type", "unspecified"),
            our_position=meta.get("our_position", "Not specified"),
            their_likely_position=meta.get("their_likely_position", "Not specified"),
            batna=meta.get("batna", "Not specified"),
            walk_away_point=meta.get("walk_away_point", "Not specified"),
            concessions_available=", ".join(meta.get("concessions_available", [])) or "None listed",
            concessions_wanted=", ".join(meta.get("concessions_wanted", [])) or "None listed",
            relationship_importance=meta.get("relationship_importance", "unspecified"),
        )

    if campaign_type == "custom":
        return CUSTOM_CAMPAIGN_PROMPT.format(
            campaign_name=campaign.get("name", "Custom Campaign"),
            primary_objective=meta.get("primary_objective", "Achieve meeting goals"),
            secondary_objectives=", ".join(meta.get("secondary_objectives", [])) or "None specified",
            key_topics=", ".join(meta.get("key_topics", [])) or "Not specified",
            success_indicators=", ".join(meta.get("success_indicators", [])) or "Not specified",
            things_to_avoid=", ".join(meta.get("things_to_avoid", [])) or "None specified",
            response_style=meta.get("response_style", "neutral"),
        )

    # Fallback: generic behavior with a small hint about campaign type
    return DEFAULT_SYSTEM_PROMPT + f"\n\n(Active campaign type: {campaign_type})"

