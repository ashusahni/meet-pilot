# MeetPilot — AI Meeting Co-Pilot

> **"Acts During Meetings, Not After."**
>
> This document is the single source of truth for the MeetPilot project — purpose, architecture, implementation detail, and future vision. It is written to be understood by both humans and LLMs.

---

## Table of Contents
1. [The Problem](#1-the-problem)
2. [The Solution](#2-the-solution)
3. [Who Is It For](#3-who-is-it-for)
4. [How It Works — Big Picture](#4-how-it-works--big-picture)
5. [Core Architecture](#5-core-architecture)
6. [Feature Breakdown](#6-feature-breakdown)
7. [Campaigns — Domain Specialization](#7-campaigns--domain-specialization)
8. [Tech Stack](#8-tech-stack)
9. [Project Structure](#9-project-structure)
10. [How to Run](#10-how-to-run)
11. [API Reference](#11-api-reference)
12. [Future Vision & Roadmap](#12-future-vision--roadmap)

---

## 1. The Problem

Meetings are broken. The problems:

- **No memory across meetings.** Teams re-debate the same topics because nobody remembers what was decided 3 weeks ago.
- **Passive listening failure.** When you zone out for 2 minutes, you miss a critical decision and there's no graceful way back in.
- **Post-meeting lag.** Follow-up emails, task assignments, and calendar blocking happen hours or days later — or never.
- **Missed context.** No one walks in prepared. "Let me pull up those notes" takes 5 minutes while the meeting waits.
- **Existing tools are reactive.** Otter.ai and Fireflies record and transcribe — *after* the meeting. They don't help you *during* it.

**MeetPilot solves this by being your AI co-pilot that is active and helpful while the meeting is happening.**

---

## 2. The Solution

MeetPilot is a **real-time AI meeting intelligence system**. It:

1. **Listens live** to your meeting via audio capture or microphone.
2. **Understands** what's being said using speech-to-text (Deepgram).
3. **Acts immediately** — suggests responses, detects tasks and decisions.
4. **Automates follow-through** — drafts and (optionally) sends emails, blocks your calendar, and generates documents *while the meeting is still running*.

The core idea: **zero friction from insight to action.** The user should not have to remember to do anything after a meeting.

---

## 3. Who Is It For

| User Type | How MeetPilot Helps |
| :--- | :--- |
| **Sales Reps** | Suggests objection-handling responses; auto-drafts follow-up emails to leads. |
| **Recruiters** | Tracks candidate feedback live; emails hiring managers automatically. |
| **Product Managers** | Uses pre-meeting briefings to prepare for syncs with complete historical context. |
| **Executives** | Pre-meeting briefings; Ghost Mode to step away without losing context. |
| **Medical/Clinical** | Maps discussed symptoms/diagnoses to ICD codes in real-time (future scope). |

The **"Campaigns"** system is how MeetPilot morphs its personality and behavior per use case.

---

## 4. How It Works — Big Picture

```
[Microphone / Deepgram Stream]
         │
         ▼
[Transcript Chunk (speaker + text + timestamp)]
         │
         ▼
[Context Engine] ─────────────────────────────────────────────
│  Layer 1: Rolling Buffer (last ~400 tokens / 2-3 min)       │
│  Layer 2: Full Session Transcript (never trimmed)           │
│  Layer 2.5: Compressed Timeline (1 sentence per 60s)        │
│  Layer 3: ChromaDB Vector Store (all past meetings)         │
└─────────────────────────────────────────────────────────────
         │
         ├──► is_question? ──► Response Generator (Groq, 1-2s)
         ├──► ghost_mode active? ──► Check name mention, hold other features
         └──► detect_decision? ──► Email Gen + Doc Gen + Calendar Blocker (Gemini)
         │
         ▼
[WebSocket → React Frontend] — Live transcript + AI cards
```

---

## 5. Core Architecture

### A. Context Engine (`backend/context_engine.py`)
The **brain** of MeetPilot. Manages a 3-layer memory hierarchy so we never send a bloated transcript to the LLM.

| Layer | What It Stores | How It's Used |
| :--- | :--- | :--- |
| **Layer 1: Rolling Buffer** | Last ~400 tokens (2-3 min of speech) | Fed to Response Generator for immediate context |
| **Layer 2: Session Transcript** | Every word spoken since meeting started | Used for end-of-meeting document generation |
| **Layer 2.5: Compressed Timeline** | 1-sentence AI summary created every 60 seconds | Used by Email Gen and Doc Gen to understand the long arc of the meeting |
| **Layer 3: Vector Store (ChromaDB)** | All past meetings, embedded as cosine-similarity vectors | Queried for Pre-Meeting Briefings |

This design solves the "infinite meeting" problem — even a 3-hour meeting can be processed without hitting LLM token limits because only the relevant slice is ever sent.

### B. LLM Router (`backend/llm_router.py`)
Two LLMs are used, each playing to its strengths:

- **Groq (Llama-3.3 70B) — Speed:** 500-800 tokens/second. Targeted at real-time features where the user needs an answer in 1-2 seconds.
- **Gemini (2.0 Flash) — Quality:** Better at structured reasoning. Used for complex features like email drafting, decision detection, and briefings.

**Priority Queue (to prevent rate limit conflicts):**
```
Priority 1 (Highest): response_generator
Priority 2:           ghost_mode
Priority 3:           decision_detector
Priority 4 (Lowest):  email_generator, document_generator, briefing, auto_blocker
```

**Fallback Strategy:** If Gemini quota is exhausted (common in early-stage usage), the router automatically falls back to Groq for quality features — the user never sees an error.

### C. WebSocket Orchestration (`backend/main.py`)
The entire pipeline is event-driven over a single WebSocket connection:
- **Frontend → Backend:** `start_meeting`, `stop_meeting`, `ghost_toggle`, `quick_input`, `send_email`
- **Backend → Frontend:** `transcript`, `ai_response`, `ghost_catchup`, `deja_vu_alert`, `automation`, `meeting_ended`

All AI features run as `asyncio` background tasks so they never block the transcript stream.

### D. Frontend (`frontend/src/`)
Three pages:
- **`LandingPage.jsx`** — App intro, campaign selection, and meeting setup.
- **`MeetingPage.jsx`** — The live co-pilot UI: real-time transcript + AI suggestion cards.
- **`CrmPage.jsx`** — Campaign performance dashboard with meeting outcome metrics.

The UI layout is split into 3 vertical panels:
- **Left (30%):** Transcript stream + speaker analytics.
- **Center (40%):** AI action cards (responses, catchups, alerts, automations).
- **Right (30%):** Campaign info + quick settings.

---

## 6. Feature Breakdown

### 🔵 Feature 1: Response Generator
- **Trigger:** A question is detected in the live transcript, or the user types a raw thought via "Quick Input".
- **Logic (`features/response_gen.py`):** Checks for question keywords ("what do you think", "any thoughts", sentence ending with `?`). Sends the rolling buffer + user notes to Groq.
- **Output:** 2-3 professional response options shown as clickable cards.
- **LLM:** Groq (1-2 seconds).
- **Campaign-Aware:** YES. In Sales Campaign mode, responses are positioned as pitches. In Medical mode, they are clinical.

---

### 👻 Feature 2: Ghost Mode
- **Trigger:** User toggles "Step Away" in the UI.
- **Logic (`features/ghost_mode.py`):** While active, all AI features are paused. The backend silently monitors the transcript for the user's name.
- **On Return:** The missed transcript is summarized via 2-stage compression:
  1. If >2000 tokens: ultra-compress to bullet points first.
  2. Final output = SUMMARY + DECISIONS MADE + "SAY THIS TO RE-ENTER" (a natural re-entry sentence).
- **LLM:** Groq.

---

---

### 📋 Feature 4: Pre-Meeting Briefing
- **Trigger:** GET request to `/api/briefing/{meeting_name}` before the meeting.
- **Logic (`features/briefing.py`):** Searches vector store for all past meetings related to the meeting name. Summarizes the relevant decisions, open tasks, and participants.
- **Output:** A briefing card with historical context, allowing the user to walk in prepared.
- **LLM:** Gemini.

---

### ✉️ Feature 5: Auto Email Generator
- **Trigger:** A TASK_ASSIGNMENT is detected in the transcript (e.g., "Priya, can you finish the report by Friday?").
- **Logic (`features/email_gen.py`):** The decision detector identifies `{task, assignee, deadline}`. This triggers automatic drafting of a professional follow-up email.
- **Output:** An email draft card with a "Confirm & Send" button. If `ENABLE_REAL_EMAIL=true`, it sends via Gmail API on user confirmation.
- **LLM:** Gemini.
- **Deduplication:** The same task (by text similarity) won't generate two email drafts.

---

### 📄 Feature 6: Document Generator
- **Trigger:** A strategic DECISION is detected (e.g., "We've decided to go with Vendor B").
- **Logic (`features/doc_gen.py`):** Uses the decision text + compressed meeting timeline to generate a professional decision rationale document (meeting notes, assumption docs, etc).
- **Output:** A document card in the Automation Feed.
- **LLM:** Gemini.

---

### 📅 Feature 7: Calendar Auto-Blocker
- **Trigger:** A task is assigned specifically to the current user (matched by `USER_NAME` in `.env`).
- **Logic (`features/auto_blocker.py`):** Reads the task and deadline, finds a free slot in Google Calendar, and blocks it.
- **Output:** Automation card confirming the calendar block.
- **Dependency:** Google Calendar API credentials (`credentials.json` + OAuth).

---

## 7. Campaigns — Domain Specialization

Campaigns are the mechanism that makes MeetPilot industry-specific. Instead of a generic AI, the user can activate a campaign that reshapes the system prompts for all features.

**Stored at:** `backend/campaigns/`

**Available Campaign Types:**
| Type | Behavior Change |
| :--- | :--- |
| `sales` | Response Gen pitches products; emails are follow-up sales sequences. |
| `recruiting` | Responses focus on candidate evaluation; emails go to hiring managers. |
| `medical` | Responses are clinical; future scope includes ICD code detection. |
| `executive` | Responses are strategic and high-level; docs are decision rationale memos. |

**Lifecycle:**
1. User creates a campaign via `POST /api/campaigns`.
2. When starting a meeting, a `campaign_id` is attached via `start_meeting_with_campaign`.
3. The campaign dict is stored in `context_engine.campaign` and threaded into every feature call.
4. After the meeting, `campaign_store.record_meeting_outcome()` updates metrics.
5. Campaign performance is visible in the CRM Dashboard.

---

## 8. Tech Stack

| Layer | Technology | Why |
| :--- | :--- | :--- |
| **Backend Framework** | FastAPI + Uvicorn | Async-first, WebSocket support, automatic OpenAPI docs. |
| **Real-time LLM** | Groq (Llama-3.3 70B) | Fastest publicly available inference at 500-800 tok/sec. |
| **Quality LLM** | Google Gemini 2.0 Flash | Best reasoning quality; used when latency is acceptable. |
| **Transcription** | Deepgram | Best-in-class real-time ASR with speaker diarization. |
| **Vector Memory** | ChromaDB | Embedded, no-infra vector DB. Cosine similarity for RAG. |
| **Google Integration** | Gmail + Calendar APIs | Email send and calendar block for task follow-through. |
| **Frontend** | React + Vite | Fast dev with HMR; component-driven UI. |
| **UI Components** | Shadcn/UI | Consistent design system. |

---

## 9. Project Structure

```
meetpilot/
│
├── backend/
│   ├── main.py                 # WebSocket + REST server; central pipeline
│   ├── config.py               # All env vars and feature flags
│   ├── context_engine.py       # 3-layer memory (The Brain)
│   ├── llm_router.py           # Groq/Gemini routing + priority queue + fallback
│   ├── vector_store.py         # ChromaDB wrapper; seed data; RAG search
│   ├── transcription.py        # Deepgram + simulated transcript stream
│   ├── audio_capture.py        # System audio capture (PyAudio)
│   ├── google_services.py      # Gmail + Calendar OAuth setup
│   │
│   ├── features/
│   │   ├── response_gen.py     # Feature 1: Response Generator
│   │   ├── ghost_mode.py       # Feature 2: Ghost Mode

│   │   ├── briefing.py         # Feature 4: Pre-Meeting Briefing
│   │   ├── email_gen.py        # Feature 5: Auto Email Generator
│   │   ├── doc_gen.py          # Feature 6: Document Generator
│   │   └── auto_blocker.py     # Feature 7: Calendar Auto-Blocker
│   │
│   └── campaigns/
│       ├── models.py            # Pydantic models for Campaign
│       ├── campaign_store.py    # In-memory CRUD + metrics tracking
│       └── campaign_context.py  # Builds campaign-specific system prompts
│
├── frontend/
│   └── src/
│       ├── pages/
│       │   ├── LandingPage.jsx  # Landing, setup, campaign selection
│       │   ├── MeetingPage.jsx  # Live co-pilot UI
│       │   └── CrmPage.jsx      # Campaign analytics dashboard
│       ├── components/
│       │   ├── TranscriptPanel.jsx
│       │   ├── AISidebar.jsx
│       │   ├── AutomationFeed.jsx
│       │   ├── PreMeetingSetup.jsx
│       │   ├── CampaignDashboard.jsx
│       │   ├── SpeakerAnalyticsPanel.jsx
│       │   └── SpeakerMappingPanel.jsx
│       └── hooks/
│           └── useWebSocket.js  # Central state; all WS message handling
│
├── data/
│   └── past_meetings/           # JSON files loaded into ChromaDB on startup
│
├── chroma_data/                 # Persisted vector DB (auto-created)
├── .env.example                 # Copy to .env; add API keys
├── requirements.txt
└── test_ws.py                   # WebSocket test to simulate a full meeting
```

---

## 10. How to Run

### Prerequisites
Get these free API keys:

| API | Link | Required? |
| :--- | :--- | :--- |
| **Groq** | https://console.groq.com | ✅ Yes |
| **Gemini** | https://aistudio.google.com | ✅ Yes |
| **Deepgram** | https://deepgram.com | Optional (simulation mode works without it) |

### Setup

```bash
# 1. Clone & navigate
cd meetpilot

# 2. Configure environment
cp .env.example .env
# Edit .env and paste your API keys

# 3. Install Python dependencies
pip install -r requirements.txt

# 4. Start backend
python -m backend.main
# → Server at http://localhost:8000
# → WebSocket at ws://localhost:8000/ws

# 5. Start frontend (separate terminal)
cd frontend
npm install
npm run dev
# → UI at http://localhost:5173
```

### Testing Without a Meeting

```bash
# Simulate a full meeting with all features triggered:
python test_ws.py
```

---

## 11. API Reference

### WebSocket Messages (Client → Server)

| Message Type | Payload | Description |
| :--- | :--- | :--- |
| `start_meeting` | `{meeting_name, user_notes, audio_mode}` | Initializes meeting. |
| `start_meeting_with_campaign` | `{...start_meeting, campaign_id}` | Meeting with campaign context. |
| `stop_meeting` | — | Ends meeting, saves to ChromaDB, emits follow-up summary. |
| `ghost_toggle` | `{active: true/false}` | Toggles Ghost Mode. |
| `quick_input` | `{text}` | User raw thought → Response Generator. |
| `send_email` | `{email_id}` | Confirms and sends a drafted email. |
| `map_speakers` | `{mapping: {Speaker1: "Alice"}}` | Maps diarized speaker labels to real names. |
| `set_notes` | `{notes}` | Updates user's pre-loaded notes mid-meeting. |

### WebSocket Messages (Server → Client)

| Message Type | Key Fields | Description |
| :--- | :--- | :--- |
| `transcript` | `speaker, text, timestamp` | Live transcript chunk. |
| `ai_response` | `options, triggered_by` | Response suggestions from Groq. |
| `ghost_catchup` | `summary, decisions, reentry_line` | Catch-up card after Ghost Mode. |

| `decision_detected` | `classification, details` | Task or decision found in speech. |
| `automation` | `action, ...` | Email draft, doc, calendar block, or follow-up summary. |
| `meeting_ended` | — | Meeting wrap signal to UI. |

### REST Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| GET | `/` | Health check. |
| GET | `/api/briefing/{meeting_name}` | Fetch pre-meeting briefing. |
| GET | `/api/stats` | Current session stats. |
| GET | `/api/transcript` | Full session transcript. |
| POST | `/api/campaigns` | Create a new campaign. |
| GET | `/api/campaigns` | List all campaigns. |
| GET | `/api/campaigns/stats` | Campaign performance metrics. |
| PUT | `/api/campaigns/{id}` | Update a campaign. |
| DELETE | `/api/campaigns/{id}` | Delete a campaign. |

---

## 12. Future Vision & Roadmap

MeetPilot is currently at **v2.0.0 Alpha**. The product works end-to-end and is live. Below is the complete vision for where it is going.

### Phase 3 — Deeper Intelligence
- **Speaker Emotion & Sentiment:** Analyze tone in real-time to visualize "meeting health" (e.g., "Bob sounds frustrated" or "Alice is very engaged").
- **Live Translation:** Real-time multilingual transcription and response suggestion for cross-language meetings.
- **Agenda Tracker:** Load a meeting agenda at the start; MeetPilot auto-maps discussion to agenda items and alerts when you're going off-track.

### Phase 4 — Full Automation
- **Jira / Linear / Asana Integration:** Convert detected TASK_ASSIGNMENTs directly into tickets without any manual step.
- **HubSpot / Salesforce CRM Writeback:** For sales campaigns, auto-create/update Contact records after every sales call.
- **Auto Meeting Summaries:** At `stop_meeting`, email a structured meeting summary to all participants.

### Phase 5 — Platform
- **Browser Extension:** Run MeetPilot inside Google Meet, Zoom, or Microsoft Teams natively in the browser — no separate app.
- **Mobile Alert App:** Notify you on your phone if your name is mentioned in a meeting you're semi-attending.
- **Multi-Tenant / Team Mode:** Share ChromaDB memory across teams so everyone benefits from organizational knowledge.
- **Specialized Industry Models:** Fine-tune Llama for specific verticals (Legal, Medical, Finance) for higher accuracy in domain-specific jargon.

### The Bigger Picture
> The goal is for MeetPilot to be invisible infrastructure. Like spell-check — it should just always be there, always helping, and you shouldn't need to think about it. A future where no task is ever missed, no email is ever forgotten, and no meeting restarts a conversation that was already had.
