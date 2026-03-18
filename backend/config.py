"""
config.py — Central configuration for MeetPilot backend.
Loads all environment variables and defines constants.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ===== API KEYS =====
DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GOOGLE_GEMINI_API_KEY = os.getenv("GOOGLE_GEMINI_API_KEY", "")
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")

# ===== APP CONFIG =====
APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("APP_PORT", "8000"))
DEBUG = os.getenv("DEBUG", "true").lower() == "true"

# ===== USER CONFIG =====
USER_NAME = os.getenv("USER_NAME", "You")
USER_EMAIL = os.getenv("USER_EMAIL", "")

# ===== CONTEXT ENGINE SETTINGS =====
ROLLING_BUFFER_MAX_TOKENS = 400          # ~2-3 min of speech
COMPRESSED_TIMELINE_INTERVAL = 60        # seconds between summaries


# ===== LLM SETTINGS =====
GROQ_MODEL = "llama-3.3-70b-versatile"
GEMINI_MODEL = "gemini-2.0-flash"

# ===== FEATURE ROUTING =====
REAL_TIME_FEATURES = [
    "response_generator",
    "ghost_mode",
    "decision_detector",
    "compressed_timeline",
]

QUALITY_FEATURES = [
    "email_generator",
    "document_generator",
    "pre_meeting_briefing",
    "auto_blocker",
]

# ===== PARTICIPANT MAPPING (update with real emails in .env or here) =====
PARTICIPANTS = {
    "Priya": os.getenv("EMAIL_PRIYA", "priya@example.com"),
    "Amit": os.getenv("EMAIL_AMIT", "amit@example.com"),
    "Sarah": os.getenv("EMAIL_SARAH", "sarah@example.com"),
    "Rahul": os.getenv("EMAIL_RAHUL", "rahul@example.com"),
    "Karma": os.getenv("EMAIL_KARMA", "karma@example.com"),
}

# ===== TASK TIME ESTIMATES (for Auto-Blocker) =====
TASK_TIME_ESTIMATES = {
    "write": 120,       # minutes
    "review": 60,
    "send": 30,
    "create": 120,
    "research": 90,
    "prepare": 90,
    "update": 60,
    "default": 60,
}

# ===== AUDIO CAPTURE =====
_audio_device_env = os.getenv("AUDIO_INPUT_DEVICE", "").strip()
AUDIO_INPUT_DEVICE = int(_audio_device_env) if _audio_device_env.lstrip("-").isdigit() else None
AUDIO_SAMPLE_RATE = 16000
AUDIO_CHANNELS = 1
AUDIO_CHUNK_SIZE = 8000         # ~500ms at 16kHz

# ===== GOOGLE OAUTH =====
GOOGLE_CREDENTIALS_FILE = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
GOOGLE_TOKEN_FILE = os.getenv("GOOGLE_TOKEN_FILE", "token.pickle")
GOOGLE_TIMEZONE = os.getenv("GOOGLE_TIMEZONE", "Asia/Kolkata")

# ===== FEATURE FLAGS =====
ENABLE_REAL_EMAIL = os.getenv("ENABLE_REAL_EMAIL", "false").lower() == "true"
ENABLE_REAL_CALENDAR = os.getenv("ENABLE_REAL_CALENDAR", "false").lower() == "true"
ENABLE_REAL_AUDIO = os.getenv("ENABLE_REAL_AUDIO", "false").lower() == "true"
