"""
llm_router.py — Routes LLM calls to Groq (real-time) or Gemini (quality).
Includes priority queue to prevent rate limit conflicts.
"""

import asyncio
import json
import time
from groq import AsyncGroq
import google.generativeai as genai
from backend.config import (
    GROQ_API_KEY,
    GOOGLE_GEMINI_API_KEY,
    GROQ_MODEL,
    GEMINI_MODEL,
    REAL_TIME_FEATURES,
    QUALITY_FEATURES,
)

# ===== INITIALIZE CLIENTS =====
groq_client = AsyncGroq(api_key=GROQ_API_KEY)
genai.configure(api_key=GOOGLE_GEMINI_API_KEY)
gemini_model = genai.GenerativeModel(GEMINI_MODEL)

# ===== PRIORITY QUEUE =====
# Priority 1 = highest (response_generator), Priority 4 = lowest (emails, docs)
PRIORITY_MAP = {
    "response_generator": 1,
    "ghost_mode": 2,
    "decision_detector": 3,
    "compressed_timeline": 4,
    "email_generator": 4,
    "document_generator": 4,
    "pre_meeting_briefing": 4,
    "auto_blocker": 4,
}

# Simple semaphore to limit concurrent Groq calls
groq_semaphore = asyncio.Semaphore(3)  # max 3 concurrent Groq calls
gemini_semaphore = asyncio.Semaphore(2)  # max 2 concurrent Gemini calls


async def call_groq(prompt: str, system_prompt: str = "", max_tokens: int = 200) -> str:
    """
    Call Groq (Llama 3.3 70B) for real-time features.
    Speed: 500-800 tokens/sec. Target: sub-second response.
    """
    async with groq_semaphore:
        try:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})

            start = time.time()
            response = await groq_client.chat.completions.create(
                model=GROQ_MODEL,
                messages=messages,
                max_tokens=max_tokens,
                temperature=0.7,
            )
            elapsed = time.time() - start
            result = response.choices[0].message.content
            print(f"[GROQ] {elapsed:.2f}s | {len(result)} chars")
            return result

        except Exception as e:
            print(f"[GROQ ERROR] {e}")
            return ""


async def call_gemini(
    prompt: str, system_prompt: str = "", max_tokens: int = 500
) -> str:
    """
    Call Gemini 2.0 Flash for quality features.
    Speed: 150-200 tokens/sec. Used for emails, docs, briefings.
    """
    async with gemini_semaphore:
        try:
            full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt

            start = time.time()
            response = await asyncio.to_thread(
                gemini_model.generate_content,
                full_prompt,
                generation_config=genai.GenerationConfig(
                    max_output_tokens=max_tokens,
                    temperature=0.7,
                ),
            )
            elapsed = time.time() - start
            result = response.text
            print(f"[GEMINI] {elapsed:.2f}s | {len(result)} chars")
            return result

        except Exception as e:
            print(f"[GEMINI ERROR] {e}")
            return ""


async def route_to_llm(
    feature_name: str, prompt: str, system_prompt: str = "", max_tokens: int = 300
) -> str:
    """
    Central routing function. Sends to Groq or Gemini based on feature type.
    NOTE: Gemini quota is currently exhausted — all calls route through Groq.
    Gemini path is preserved for when quota resets.
    """
    if feature_name in REAL_TIME_FEATURES:
        return await call_groq(prompt, system_prompt, min(max_tokens, 200))
    elif feature_name in QUALITY_FEATURES:
        # Try Gemini first; fall back to Groq on any failure
        if GOOGLE_GEMINI_API_KEY:
            result = await call_gemini(prompt, system_prompt, max_tokens)
            if result:
                return result
        # Groq fallback for quality features (quota exhausted or no key)
        print(f"[ROUTER] Gemini unavailable for {feature_name}, using Groq fallback")
        return await call_groq(prompt, system_prompt, min(max_tokens, 400))
    else:
        return await call_groq(prompt, system_prompt, min(max_tokens, 200))
