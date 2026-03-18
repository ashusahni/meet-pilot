import os
from dotenv import load_dotenv

load_dotenv()

# Test Groq
print("=== Testing Groq ===")
try:
    from groq import Groq

    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": "Say hello in one sentence."}],
        max_tokens=50,
    )
    print(f"✅ Groq works: {response.choices[0].message.content}")
except Exception as e:
    print(f"❌ Groq error: {e}")

# Test Gemini
print("\n=== Testing Gemini ===")
try:
    import google.generativeai as genai

    genai.configure(api_key=os.getenv("GOOGLE_GEMINI_API_KEY"))
    model = genai.GenerativeModel("gemini-2.0-flash")
    response = model.generate_content("Say hello in one sentence.")
    print(f"✅ Gemini works: {response.text}")
except Exception as e:
    print(f"❌ Gemini error: {e}")

print("\n=== API Keys Loaded ===")
groq_key = os.getenv("GROQ_API_KEY", "")
gemini_key = os.getenv("GOOGLE_GEMINI_API_KEY", "")
print(f"Groq key: {'SET (' + groq_key[:8] + '...)' if groq_key else 'MISSING'}")
print(f"Gemini key: {'SET (' + gemini_key[:8] + '...)' if gemini_key else 'MISSING'}")
