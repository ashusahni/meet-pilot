"""
transcription.py — Deepgram live streaming + simulated mode for testing.

Two modes:
  1. LiveDeepgramTranscription — real audio via AudioCapture → Deepgram Nova-2
  2. start_simulated_stream     — pre-written script for demo/testing (always available)

Speaker mapping:
  Deepgram returns "Speaker 0", "Speaker 1", etc.
  Call set_speaker_map({"0": "Priya", "1": "Amit"}) to use real names.
"""

import asyncio
import time
from datetime import datetime
from typing import Callable, Optional
from backend.config import DEEPGRAM_API_KEY

# ===== GLOBAL SPEAKER MAP (updated via WebSocket message from frontend) =====
_speaker_map: dict[str, str] = {}  # {"0": "Priya", "1": "Amit", ...}


def set_speaker_map(mapping: dict[str, str]):
    """Update the speaker ID → real name mapping."""
    global _speaker_map
    _speaker_map = mapping
    print(f"[Transcription] Speaker map updated: {mapping}")


def resolve_speaker(speaker_id) -> str:
    """Convert Deepgram speaker ID (int or str) to real name or fallback."""
    key = str(speaker_id)
    return _speaker_map.get(key, f"Speaker {speaker_id}")


# ===== LIVE DEEPGRAM TRANSCRIPTION =====

class LiveDeepgramTranscription:
    """
    Connects AudioCapture → Deepgram WebSocket → on_transcript_chunk callback.

    Usage:
        capture = AudioCapture()
        live = LiveDeepgramTranscription(capture, on_transcript_chunk)
        await live.start()
        # ...meeting in progress...
        await live.stop()
    """

    def __init__(self, audio_capture, on_transcript_chunk: Callable):
        self.audio_capture = audio_capture
        self.on_transcript_chunk = on_transcript_chunk
        self._connection = None
        self._sender_task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self):
        """Open Deepgram WebSocket and start streaming audio."""
        if not DEEPGRAM_API_KEY:
            raise RuntimeError("DEEPGRAM_API_KEY not set in environment.")

        from deepgram import DeepgramClient, LiveTranscriptionEvents, LiveOptions

        deepgram = DeepgramClient(DEEPGRAM_API_KEY)
        self._connection = deepgram.listen.asynclive.v("1")
        self._running = True

        # Register event handlers
        async def on_message(_conn, result, **kwargs):
            try:
                channel = result.channel
                alt = channel.alternatives[0]
                transcript = alt.transcript
                if not transcript or not result.is_final:
                    return

                # Resolve speaker from diarization words
                speaker_id = 0
                if alt.words:
                    word = alt.words[0]
                    if hasattr(word, "speaker") and word.speaker is not None:
                        speaker_id = word.speaker

                speaker_name = resolve_speaker(speaker_id)
                ts = time.time()
                time_str = datetime.now().strftime("%H:%M:%S")

                await self.on_transcript_chunk(speaker_name, transcript, ts, time_str)

            except Exception as e:
                print(f"[Deepgram] on_message error: {e}")

        async def on_error(_conn, error, **kwargs):
            print(f"[Deepgram] Error: {error}")

        async def on_close(_conn, _close, **kwargs):
            print("[Deepgram] Connection closed.")
            self._running = False

        self._connection.on(LiveTranscriptionEvents.Transcript, on_message)
        self._connection.on(LiveTranscriptionEvents.Error, on_error)
        self._connection.on(LiveTranscriptionEvents.Close, on_close)

        options = LiveOptions(
            model="nova-2",
            language="en",
            smart_format=True,
            punctuate=True,
            diarize=True,
            interim_results=True,
            endpointing=300,
            encoding="linear16",
            sample_rate=16000,
            channels=1,
        )

        started = await self._connection.start(options)
        if not started:
            raise RuntimeError("Failed to start Deepgram connection.")

        print("[Deepgram] Connection open. Streaming audio...")

        # Start the audio sender task
        self._sender_task = asyncio.create_task(self._send_audio())

    async def _send_audio(self):
        """Read chunks from AudioCapture queue and send to Deepgram."""
        chunk_count = 0
        try:
            async for chunk in self.audio_capture.read_chunks():
                if not self._running:
                    break
                if self._connection:
                    await self._connection.send(chunk)
                    chunk_count += 1
                    if chunk_count % 100 == 0:
                        print(f"[Deepgram] Sent {chunk_count} audio chunks to Deepgram")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[Deepgram] Audio sender error: {e}")

    async def stop(self):
        """Close Deepgram connection and cancel sender task."""
        self._running = False
        if self._sender_task:
            self._sender_task.cancel()
            try:
                await self._sender_task
            except asyncio.CancelledError:
                pass
        if self._connection:
            await self._connection.finish()
            self._connection = None
        print("[Deepgram] Stopped.")


# ===== DEMO SCRIPT (simulated meeting — ALWAYS keep as fallback) =====

DEMO_SCRIPT = [
    {"speaker": "Amit", "text": "Alright everyone, let's start the weekly product sync. First item is the analytics vendor decision.", "delay": 2},
    {"speaker": "Priya", "text": "I've been evaluating the three vendors we discussed last time. Vendor A at 2 lakh per month, Vendor B at 3.2 lakh, and Vendor C at 5 lakh.", "delay": 4},
    {"speaker": "Sarah", "text": "What about the feature comparison? Last time we said Vendor B had the best feature-to-cost ratio.", "delay": 3},
    {"speaker": "Priya", "text": "Exactly. Vendor B still comes out on top. They have real-time dashboards, API access, and custom reports included.", "delay": 4},
    {"speaker": "Amit", "text": "What do you think about the analytics vendor decision? Should we finalize Vendor B?", "delay": 3},
    {"speaker": "Rahul", "text": "I agree. The 3.2 lakh price point fits our Q3 budget perfectly.", "delay": 3},
    {"speaker": "Amit", "text": "Great, let's go with Vendor B. Priya, can you handle the contract negotiation and close by end of next week?", "delay": 4},
    {"speaker": "Priya", "text": "Sure, I'll reach out to their sales team today.", "delay": 2},
    {"speaker": "Sarah", "text": "Moving to the mobile app redesign. Rahul, where are we with the onboarding simplification?", "delay": 3},
    {"speaker": "Rahul", "text": "The wireframes for the 2-step onboarding are almost done. Current 5-step flow has a 68 percent drop-off at step 3.", "delay": 4},
    {"speaker": "Amit", "text": "Let's prioritize this. Sarah, can you write user stories for the new onboarding by Thursday?", "delay": 3},
    {"speaker": "Sarah", "text": "Absolutely. I'll coordinate with design for final mockups too.", "delay": 2},
    {"speaker": "Rahul", "text": "We should also discuss the Q3 marketing budget. Amit, you proposed 5 lakh last time.", "delay": 3},
    {"speaker": "Amit", "text": "Right. 5 lakh total but start digital-only for month one based on Sarah's Q2 event ROI concerns.", "delay": 4},
    {"speaker": "Sarah", "text": "Makes sense. Q2 events showed 1.2x ROI versus 3.5x for digital.", "delay": 3},
    {"speaker": "Amit", "text": "Decision made. 5 lakh budget, digital-first month one, evaluate then decide on events. Rahul owns the campaign.", "delay": 4},
    {"speaker": "Rahul", "text": "Got it. Digital campaign plan ready by Monday.", "delay": 2},
    {"speaker": "Amit", "text": "Perfect. That wraps up our sync. Great decisions today team.", "delay": 2},
]


async def start_simulated_stream(on_transcript_chunk: Callable):
    """Simulate a meeting for testing/demo. No mic or Deepgram needed."""
    print("[Transcription] Starting simulated meeting...")
    for entry in DEMO_SCRIPT:
        await asyncio.sleep(entry["delay"])
        await on_transcript_chunk(
            entry["speaker"],
            entry["text"],
            time.time(),
            datetime.now().strftime("%H:%M:%S"),
        )
    print("[Transcription] Simulated meeting complete.")
