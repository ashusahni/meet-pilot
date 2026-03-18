"""
main.py — MeetPilot Backend Server.
FastAPI app with WebSocket (real-time) + REST (briefing) endpoints.
Orchestrates: transcription → context engine → features → frontend.
"""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.config import (
    APP_HOST,
    APP_PORT,
    USER_NAME,
    ENABLE_REAL_AUDIO,
    ENABLE_REAL_EMAIL,
)
from backend.context_engine import ContextEngine
from backend.vector_store import VectorStore, load_past_meetings
from backend.transcription import (
    start_simulated_stream,
    LiveDeepgramTranscription,
    set_speaker_map,
)

# Features
from backend.features.response_gen import generate_responses, is_question, get_default_tones
from backend.features.ghost_mode import generate_catchup, check_name_mention
from backend.features.email_gen import detect_decision, generate_email, get_email_draft, send_email_by_id
from backend.features.doc_gen import generate_document
from backend.features.auto_blocker import block_calendar
from backend.features.briefing import generate_briefing
from backend.features.meeting_intelligence import MeetingIntelligence
from backend.campaigns.campaign_store import CampaignStore
from backend.campaigns.models import CampaignCreate, CampaignUpdate

# ===== GLOBAL STATE =====
context_engine = ContextEngine()
vector_store: VectorStore = None
campaign_store: CampaignStore = CampaignStore()
meeting_intelligence = MeetingIntelligence(user_name=USER_NAME)
connected_clients: list[WebSocket] = []
meeting_active = False
compression_task = None
intelligence_task = None
_simulated_task = None  # tracked so we can cancel on stop_meeting

# Live audio / Deepgram
_audio_capture = None
_deepgram_stream = None

# Google services (lazy-initialized when first needed)
_gmail_service = None
_calendar_service = None


def _init_google_services():
    """Lazy-init Google OAuth services. Called on first real email/calendar use."""
    global _gmail_service, _calendar_service
    if _gmail_service is not None:
        return
    try:
        from backend.google_services import get_google_services
        _gmail_service, _calendar_service = get_google_services()
        print("[Google] OAuth services initialized.")
    except Exception as e:
        print(f"[Google] Could not initialize services: {e}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup and shutdown logic."""
    global vector_store
    print("\n[MeetPilot] Backend Starting...")
    vector_store = VectorStore(persist_dir="./chroma_data")
    load_past_meetings(vector_store)
    print(f"[OK] Vector store ready ({vector_store.collection.count()} chunks)")
    print(f"[OK] User: {USER_NAME}")
    print(f"[OK] Server: http://localhost:{APP_PORT}")
    print(f"[OK] WebSocket: ws://localhost:{APP_PORT}/ws")
    print(f"[OK] Real audio: {ENABLE_REAL_AUDIO} | Real email: {ENABLE_REAL_EMAIL}")
    print("=" * 50)
    yield
    # Shutdown: stop audio if running
    if _audio_capture and _audio_capture.capturing:
        await _audio_capture.stop()
    if _deepgram_stream:
        await _deepgram_stream.stop()
    print("\n[MeetPilot] Backend Shutting Down...")


app = FastAPI(title="MeetPilot", version="2.0.0", lifespan=lifespan)

# CORS for React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ===== BROADCAST TO ALL CONNECTED CLIENTS =====
async def broadcast(message: dict):
    """Send message to all connected WebSocket clients."""
    data = json.dumps(message)
    disconnected = []
    for client in connected_clients:
        try:
            await client.send_text(data)
        except Exception:
            disconnected.append(client)
    for client in disconnected:
        connected_clients.remove(client)


# ===== TRANSCRIPT CHUNK HANDLER =====
async def on_transcript_chunk(speaker: str, text: str, timestamp: float, time_str: str):
    """
    Called for every transcript chunk from Deepgram/simulation.
    This is the CENTRAL PIPELINE — all features branch from here.
    """
    print(f"[TRANSCRIPT] {speaker}: {text[:80]}")

    # 1. Add to context engine (Layer 1 + Layer 2)
    context_engine.add_segment(speaker, text, timestamp, time_str)

    # 2. Broadcast to frontend (live transcript)
    await broadcast(
        {
            "type": "transcript",
            "speaker": speaker,
            "text": text,
            "timestamp": time_str,
        }
    )

    # 3. Meeting Intelligence Engine (synchronous step)
    meeting_intelligence.process_transcript(speaker, text, timestamp, campaign=context_engine.campaign)
    for alert in meeting_intelligence.get_pending_broadcasts():
        await broadcast(alert)

    # 4. Ghost Mode: check name mention
    if context_engine.ghost.active:
        mention = check_name_mention(text, USER_NAME)
        if mention:
            await broadcast(mention)
        return  # Don't trigger other features during ghost mode

    # 5. Response Generator: check if question was asked
    if is_question(text):
        asyncio.create_task(_handle_response_gen(text))

    # 6. Decision Detector: run in background with recent context
    recent_context = context_engine.get_recent_segments_text(count=6)
    asyncio.create_task(_handle_decision_detection(text, recent_context))


async def _handle_response_gen(_trigger_text: str):
    """Background: generate response options when question detected."""
    try:
        context = context_engine.get_context_for_response_gen()
        result = await generate_responses(
             context, 
             campaign=context_engine.campaign,
             target_tone=context_engine.tone_preference
        )
        await broadcast(result)
        print("[RESPONSE GEN] Sent options")
    except Exception as e:
        print(f"[RESPONSE GEN ERROR] {e}")


async def _handle_decision_detection(text: str, recent_context: str):
    """Background: detect decisions/tasks and trigger automations."""
    try:
        detection = await detect_decision(text, recent_context)
        if not detection:
            return

        classification = detection["classification"]
        print(
            f"[DECISION] {classification}: {detection.get('task', detection.get('decision', ''))[:60]}"
        )

        # Broadcast detection to frontend
        await broadcast(
            {
                "type": "decision_detected",
                "classification": classification,
                "details": detection,
            }
        )

        if classification == "TASK_ASSIGNMENT" and detection.get("assignee"):
            import difflib
            # Deduplication check (by task text > 0.85 similarity)
            is_duplicate = False
            for prev in context_engine.detected_decisions:
                sim = difflib.SequenceMatcher(None, prev.get("task", "").lower(), detection.get("task", "").lower()).ratio()
                if sim > 0.85:
                    is_duplicate = True
                    break
            
            if is_duplicate:
                return

            context_engine.detected_decisions.append(detection)

            timeline = context_engine.get_compressed_timeline_text()
            email_task = generate_email(
                detection["assignee"],
                detection["task"],
                detection.get("deadline", ""),
                timeline,
            )

            # Auto-blocker only if assigned to current user
            blocker_task = None
            if detection["assignee"].lower() == USER_NAME.lower():
                calendar_service = _calendar_service
                blocker_task = block_calendar(
                    detection["task"],
                    detection["assignee"],
                    calendar_service=calendar_service,
                )

            tasks = [email_task]
            if blocker_task:
                tasks.append(blocker_task)

            results = await asyncio.gather(*tasks)
            for result in results:
                if result:
                    await broadcast(result)

        elif classification == "DECISION":
            # Track major decisions so we can summarize follow-ups at the end.
            context_engine.detected_decisions.append(detection)

            timeline = context_engine.get_compressed_timeline_text()
            doc_result = await generate_document(
                detection.get("decision", ""),
                timeline,
                context_engine.meeting_name or "Team Meeting",
            )
            await broadcast(doc_result)

    except Exception as e:
        print(f"[DECISION DETECTION ERROR] {e}")


# ===== BACKGROUND TASKS =====
async def compression_loop():
    """Background: compress timeline every 60 seconds."""
    while meeting_active:
        await asyncio.sleep(10)
        if not meeting_active:
            break
        try:
            await context_engine.maybe_compress()
        except Exception as e:
            print(f"[COMPRESSION ERROR] {e}")


async def intelligence_loop():
    """Background: check for meeting health, silence, and summary every 25s."""
    last_summary_time = time.time()
    
    while meeting_active:
        await asyncio.sleep(25)
        if not meeting_active or context_engine.ghost.active:
            continue
        try:
            updates = meeting_intelligence.get_periodic_updates(campaign=context_engine.campaign)
            for update in updates:
                await broadcast(update)
                
            # Period Meeting Automation Summary (every 5 mins = 300s)
            now = time.time()
            if now - last_summary_time > 300:
                tasks = [d for d in context_engine.detected_decisions if d.get("classification") == "TASK_ASSIGNMENT"]
                docs = [d for d in context_engine.detected_decisions if d.get("classification") == "DECISION"]
                
                sum_tasks = len(tasks)
                from backend.features.email_gen import _email_drafts
                sum_emails = len(_email_drafts)
                sum_docs = len(docs)
                sum_blocks = len([d for d in tasks if d.get("assignee", "").lower() == USER_NAME.lower()])
                
                await broadcast({
                     "type": "automation",
                     "action": "meeting_summary",
                     "tasks_detected": sum_tasks,
                     "emails_drafted": sum_emails,
                     "docs_generated": sum_docs,
                     "calendar_blocks": sum_blocks
                })
                last_summary_time = now

        except Exception as e:
            print(f"[INTELLIGENCE ERROR] {e}")


# ===== LIVE AUDIO HELPERS =====
async def _start_live_audio():
    """Start AudioCapture + LiveDeepgramTranscription."""
    global _audio_capture, _deepgram_stream
    from backend.audio_capture import AudioCapture

    if _audio_capture and _audio_capture.capturing:
        return {"capturing": True, "device": _audio_capture.device_name}

    _audio_capture = AudioCapture()
    status = await _audio_capture.start()

    _deepgram_stream = LiveDeepgramTranscription(_audio_capture, on_transcript_chunk)
    await _deepgram_stream.start()

    return status


async def _stop_live_audio():
    """Stop Deepgram then AudioCapture."""
    global _audio_capture, _deepgram_stream
    if _deepgram_stream:
        await _deepgram_stream.stop()
        _deepgram_stream = None
    if _audio_capture:
        await _audio_capture.stop()
        _audio_capture = None


# ===== WEBSOCKET ENDPOINT =====
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    connected_clients.append(ws)
    print(f"[WS] Client connected. Total: {len(connected_clients)}")

    try:
        while True:
            data = await ws.receive_text()
            message = json.loads(data)
            await handle_client_message(message, ws)
    except WebSocketDisconnect:
        connected_clients.remove(ws)
        print(f"[WS] Client disconnected. Total: {len(connected_clients)}")
    except Exception as e:
        print(f"[WS ERROR] {e}")
        if ws in connected_clients:
            connected_clients.remove(ws)


async def handle_client_message(message: dict, _ws: WebSocket):
    """Handle messages from the React frontend."""
    global meeting_active, compression_task, intelligence_task, _simulated_task
    msg_type = message.get("type", "")

    if msg_type in ("start_meeting", "start_meeting_with_campaign"):
        meeting_active = True
        context_engine.reset()
        context_engine.meeting_name = message.get("meeting_name", "Team Meeting")
        context_engine.user_notes = message.get("user_notes", "")
        audio_mode = message.get("audio_mode", "simulation")  # "live" | "simulation"

        # Optional campaign association
        campaign_id = message.get("campaign_id")
        active_campaign = None
        if campaign_id:
            active_campaign = campaign_store.get_campaign(campaign_id)
            context_engine.campaign = active_campaign.dict() if active_campaign else None
        else:
            context_engine.campaign = None

        tone_defaults = get_default_tones(context_engine.campaign)

        print(f"\n🎙️ Meeting started: {context_engine.meeting_name} [{audio_mode}]")

        meeting_intelligence.reset()
        compression_task = asyncio.create_task(compression_loop())
        intelligence_task = asyncio.create_task(intelligence_loop())

        # Only start live audio when user selected "live" AND real audio is enabled.
        if audio_mode == "live" and ENABLE_REAL_AUDIO:
            try:
                status = await _start_live_audio()
                await broadcast({
                    "type": "audio_status",
                    "capturing": status["capturing"],
                    "device": status["device"],
                })
            except Exception as e:
                print(f"[Audio] Live audio failed: {e}. Falling back to simulation.")
                _simulated_task = asyncio.create_task(start_simulated_stream(on_transcript_chunk))
                await broadcast({"type": "audio_status", "capturing": False, "device": "simulation"})
        else:
            _simulated_task = asyncio.create_task(start_simulated_stream(on_transcript_chunk))

        await broadcast(
            {
                "type": "meeting_started",
                "meeting_name": context_engine.meeting_name,
                "campaign_id": active_campaign.id if active_campaign else None,
                "campaign_type": active_campaign.campaign_type if active_campaign else None,
                "tone_defaults": tone_defaults,
            }
        )

    elif msg_type == "stop_meeting":
        meeting_active = False
        print(f"\n⏹️ Meeting ended: {context_engine.meeting_name}")

        # Cancel simulated stream so it stops sending chunks
        if _simulated_task and not _simulated_task.done():
            _simulated_task.cancel()
            _simulated_task = None

        await _stop_live_audio()

        # Save to ChromaDB — wrapped so a failure never blocks meeting_ended
        try:
            full_text = context_engine.get_session_text()
            if full_text:
                vector_store.add_meeting_chunks(
                    [
                        {
                            "text": full_text[:2000],
                            "meeting_name": context_engine.meeting_name,
                            "date": time.strftime("%Y-%m-%d"),
                            "participants": ", ".join(context_engine.participants)
                            if context_engine.participants
                            else USER_NAME,
                            "decisions": "; ".join(
                                d.get("decision", d.get("task", ""))
                                for d in context_engine.detected_decisions
                            ),
                            "owners": "; ".join(
                                d.get("assignee", "")
                                for d in context_engine.detected_decisions
                                if d.get("assignee")
                            ),
                            "status": "Just discussed",
                        }
                    ]
                )
        except Exception as e:
            print(f"[STOP] ChromaDB save failed (non-fatal): {e}")

        # Emit a consolidated follow-up summary automation card if we captured any tasks/decisions.
        tasks = [
            d
            for d in context_engine.detected_decisions
            if d.get("classification") == "TASK_ASSIGNMENT"
        ]
        decisions = [
            d
            for d in context_engine.detected_decisions
            if d.get("classification") == "DECISION"
        ]

        # Update campaign performance metrics if this meeting was associated with a campaign.
        campaign_meta = context_engine.campaign
        campaign_id = campaign_meta.get("id") if isinstance(campaign_meta, dict) else None
        if campaign_id:
            campaign_store.record_meeting_outcome(
                campaign_id,
                tasks=len(tasks),
                decisions=len(decisions),
                emails_drafted=len(tasks),
            )

        if tasks or decisions:
            await broadcast(
                {
                    "type": "automation",
                    "action": "followup_summary",
                    "meeting_name": context_engine.meeting_name or "Team Meeting",
                    "total_tasks": len(tasks),
                    "total_decisions": len(decisions),
                    "tasks": [
                        {
                            "task": t.get("task", ""),
                            "assignee": t.get("assignee", ""),
                            "deadline": t.get("deadline", ""),
                        }
                        for t in tasks
                    ],
                    "decisions": [d.get("decision", "") for d in decisions],
                }
            )

        await broadcast({"type": "meeting_ended"})

    elif msg_type == "start_live_audio":
        try:
            status = await _start_live_audio()
            await broadcast({
                "type": "audio_status",
                "capturing": status["capturing"],
                "device": status["device"],
            })
        except Exception as e:
            await broadcast({"type": "audio_status", "capturing": False, "device": str(e)})

    elif msg_type == "stop_live_audio":
        await _stop_live_audio()
        await broadcast({"type": "audio_status", "capturing": False, "device": "none"})

    elif msg_type == "map_speakers":
        mapping = message.get("mapping", {})
        set_speaker_map(mapping)
        await broadcast({"type": "speakers_mapped", "mapping": mapping})

    elif msg_type == "ghost_toggle":
        if message.get("active"):
            context_engine.activate_ghost()
            await broadcast({"type": "ghost_activated"})
        else:
            missed = context_engine.deactivate_ghost()
            missed_text = context_engine.get_missed_text(missed)
            if missed_text:
                catchup = await generate_catchup(missed_text, context_engine)
                await broadcast(catchup)
            else:
                await broadcast(
                    {
                        "type": "ghost_catchup",
                        "summary": "Nothing significant was discussed while you were away.",
                        "decisions": "None",
                        "reentry_line": "I'm back — what did I miss?",
                    }
                )

    elif msg_type == "quick_input":
        raw_thought = message.get("text", "")
        if raw_thought:
            context = context_engine.get_context_for_response_gen()
            result = await generate_responses(
                context,
                quick_input=raw_thought,
                campaign=context_engine.campaign,
                target_tone=context_engine.tone_preference,
            )
            await broadcast(result)
            
    elif msg_type == "set_tone_preference":
        # Used by the frontend ToneControlPanel to override the default campaign tone
        auto = message.get("auto", True)
        if auto:
            context_engine.tone_preference = None
        else:
            context_engine.tone_preference = message.get("tone", "Professional")
            
    elif msg_type == "regenerate_response":
        # Usually sent when the user selects a quick tone filter to regenerate specifically
        tone = message.get("tone")
        if tone:
            context = context_engine.get_context_for_response_gen()
            result = await generate_responses(
                context,
                campaign=context_engine.campaign,
                target_tone=tone
            )
            await broadcast(result)

    elif msg_type == "send_email":
        email_id = message.get("email_id", "")
        print(f"[EMAIL] Send confirmed: {email_id}")

        if ENABLE_REAL_EMAIL:
            # Lazy-init Google services on first use
            if _gmail_service is None:
                await asyncio.to_thread(_init_google_services)

            if _gmail_service:
                result = await send_email_by_id(email_id, _gmail_service)
                await broadcast(result)
                # Best-effort: increment email_sent metric for active campaign on successful send.
                if result.get("message_id"):
                    campaign_meta = context_engine.campaign
                    campaign_id = campaign_meta.get("id") if isinstance(campaign_meta, dict) else None
                    if campaign_id:
                        campaign_store.record_email_sent(campaign_id)
            else:
                await broadcast({
                    "type": "email_sent",
                    "email_id": email_id,
                    "error": "Gmail not authenticated. Check credentials.json.",
                })
        else:
            # Simulated send — just confirm in UI
            draft = get_email_draft(email_id)
            await broadcast({
                "type": "email_sent",
                "email_id": email_id,
                "recipient": draft.get("email", "") if draft else "",
                "message_id": "simulated",
            })
            # In simulation mode we treat the send as successful for metrics.
            campaign_meta = context_engine.campaign
            campaign_id = campaign_meta.get("id") if isinstance(campaign_meta, dict) else None
            if campaign_id:
                campaign_store.record_email_sent(campaign_id)

    elif msg_type == "set_notes":
        context_engine.user_notes = message.get("notes", "")


# ===== REST ENDPOINTS =====
@app.get("/")
async def root():
    return {"app": "MeetPilot", "status": "running", "version": "2.0.0"}


@app.get("/api/briefing/{meeting_name}")
async def get_briefing(meeting_name: str):
    """Pre-meeting briefing endpoint."""
    result = await generate_briefing(meeting_name, vector_store)
    return JSONResponse(content=result)


@app.get("/api/stats")
async def get_stats():
    """Get current meeting stats."""
    audio_capturing = _audio_capture.capturing if _audio_capture else False
    audio_device = _audio_capture.device_name if _audio_capture else "none"
    return {
        "meeting_active": meeting_active,
        "meeting_name": context_engine.meeting_name,
        "transcript_segments": len(context_engine.session_transcript),
        "compressed_timeline_entries": len(context_engine.compressed_timeline),
        "decisions_detected": len(context_engine.detected_decisions),
        "ghost_mode_active": context_engine.ghost.active,
        "vector_store_chunks": vector_store.collection.count() if vector_store else 0,
        "audio_capturing": audio_capturing,
        "audio_device": audio_device,
        "real_email_enabled": ENABLE_REAL_EMAIL,
        "gmail_authenticated": _gmail_service is not None,
    }


# ===== CAMPAIGN ENDPOINTS =====
@app.post("/api/campaigns")
async def create_campaign(campaign: CampaignCreate):
    created = campaign_store.create_campaign(campaign)
    return created


@app.get("/api/campaigns")
async def list_campaigns():
    return campaign_store.list_campaigns()


@app.get("/api/campaigns/stats")
async def get_campaign_stats():
    """Get lightweight performance metrics for all campaigns."""
    campaigns = campaign_store.list_campaigns()
    return [
        {
            "id": c.id,
            "name": c.name,
            "campaign_type": c.campaign_type,
            "meetings_run": c.meetings_run,
            "tasks_detected": c.tasks_detected,
            "decisions_detected": c.decisions_detected,
            "emails_drafted": c.emails_drafted,
            "emails_sent": c.emails_sent,
            "last_used_at": c.last_used_at.isoformat() if c.last_used_at else None,
        }
        for c in campaigns
    ]


@app.get("/api/campaigns/{campaign_id}")
async def get_campaign(campaign_id: str):
    campaign = campaign_store.get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


@app.put("/api/campaigns/{campaign_id}")
async def update_campaign(campaign_id: str, payload: CampaignUpdate):
    campaign = campaign_store.update_campaign(campaign_id, payload)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


@app.delete("/api/campaigns/{campaign_id}")
async def delete_campaign(campaign_id: str):
    deleted = campaign_store.delete_campaign(campaign_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"ok": True}


@app.get("/api/transcript")
async def get_transcript():
    """Get full session transcript."""
    return {
        "segments": [
            {"speaker": s.speaker, "text": s.text, "timestamp": s.time_str}
            for s in context_engine.session_transcript
        ]
    }


@app.get("/api/audio/devices")
async def list_audio_devices():
    """List available audio input devices."""
    try:
        from backend.audio_capture import list_audio_devices as _list
        return {"devices": _list()}
    except Exception as e:
        return {"devices": [], "error": str(e)}


# ===== RUN SERVER =====
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host=APP_HOST, port=APP_PORT, reload=True)
