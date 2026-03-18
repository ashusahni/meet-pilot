"""
context_engine.py — The brain of MeetPilot.
Manages 3 layers of context + compressed timeline.

Layer 1: Rolling Buffer (~400 tokens, last 2-3 min)
Layer 2: Session Transcript (full meeting, never trimmed)
Layer 2.5: Compressed Timeline (1-sentence summary every 60s)
Layer 3: ChromaDB Vector Store (past meetings)
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional
from backend.config import ROLLING_BUFFER_MAX_TOKENS, COMPRESSED_TIMELINE_INTERVAL
from backend.llm_router import call_groq


@dataclass
class TranscriptSegment:
    """A single chunk of transcript with metadata."""
    speaker: str
    text: str
    timestamp: float  # unix timestamp
    time_str: str     # human readable "10:03:42"


@dataclass
class GhostState:
    """Tracks ghost mode state."""
    active: bool = False
    start_time: Optional[float] = None
    end_time: Optional[float] = None


class ContextEngine:
    """
    Central context manager. All features read from here.
    Never sends full transcript to LLM — only the relevant slice.
    """

    def __init__(self):
        # Layer 1: Rolling Buffer (last ~400 tokens)
        self.rolling_buffer: list[TranscriptSegment] = []
        self.rolling_buffer_tokens: int = 0

        # Layer 2: Session Transcript (complete, never trimmed)
        self.session_transcript: list[TranscriptSegment] = []

        # Layer 2.5: Compressed Timeline (1-sentence summaries)
        self.compressed_timeline: list[str] = []
        self._last_compression_time: float = time.time()
        self._compression_buffer: list[TranscriptSegment] = []

        # Ghost Mode state
        self.ghost: GhostState = GhostState()

        # Decision tracking (for deduplication)
        self.detected_decisions: list[dict] = []

        # Meeting metadata
        self.meeting_name: str = ""
        self.meeting_start_time: Optional[float] = None
        self.participants: list[str] = []

        # User's pre-loaded notes
        self.user_notes: str = ""

        # Active campaign configuration (if any) for this meeting.
        # Stored as a plain dict so it can be easily serialized in messages.
        self.campaign: Optional[dict] = None

        # User's current tone preference mapped from ToneControlPanel
        self.tone_preference: Optional[str] = None

    def add_segment(self, speaker: str, text: str, timestamp: float, time_str: str) -> TranscriptSegment:
        """
        Add a new transcript segment. Called by transcription handler
        for every chunk that arrives from Deepgram.
        """
        segment = TranscriptSegment(
            speaker=speaker,
            text=text,
            timestamp=timestamp,
            time_str=time_str,
        )

        # Layer 2: Always append to full session transcript
        self.session_transcript.append(segment)

        # Layer 1: Add to rolling buffer, trim if over limit
        self.rolling_buffer.append(segment)
        self.rolling_buffer_tokens += self._estimate_tokens(text)
        self._trim_rolling_buffer()

        # Accumulate for compression
        self._compression_buffer.append(segment)

        return segment

    def get_rolling_buffer_text(self) -> str:
        """Get Layer 1 as plain text. Used by Response Generator."""
        return "\n".join(
            f"{s.speaker}: {s.text}" for s in self.rolling_buffer
        )

    def get_session_text(self) -> str:
        """Get Layer 2 as plain text. Careful — can be very long!"""
        return "\n".join(
            f"[{s.time_str}] {s.speaker}: {s.text}" for s in self.session_transcript
        )

    def get_recent_segments_text(self, count: int = 3) -> str:
        """Get last N segments as text. Used by Déjà Vu for embedding."""
        segments = self.session_transcript[-count:] if self.session_transcript else []
        return "\n".join(f"{s.speaker}: {s.text}" for s in segments)

    def get_compressed_timeline_text(self) -> str:
        """Get Layer 2.5 as plain text. Used by Email/Doc generators."""
        return "\n".join(
            f"- {summary}" for summary in self.compressed_timeline
        )

    def get_context_for_response_gen(self) -> str:
        """
        Build context specifically for Response Generator.
        Rolling buffer + user notes. Max ~600 tokens.
        """
        buffer_text = self.get_rolling_buffer_text()
        context = f"RECENT CONVERSATION:\n{buffer_text}"
        if self.user_notes:
            context += f"\n\nYOUR NOTES AND OPINIONS:\n{self.user_notes}"
        return context

    # ===== GHOST MODE =====

    def activate_ghost(self):
        """User stepped away."""
        self.ghost.active = True
        self.ghost.start_time = time.time()
        self.ghost.end_time = None
        print(f"[GHOST] Activated at {self.ghost.start_time}")

    def deactivate_ghost(self) -> list[TranscriptSegment]:
        """
        User came back. Returns the missed segments.
        """
        self.ghost.active = False
        self.ghost.end_time = time.time()

        # Extract missed segments (between start and end)
        missed = [
            s for s in self.session_transcript
            if self.ghost.start_time <= s.timestamp <= self.ghost.end_time
        ]

        print(f"[GHOST] Deactivated. Missed {len(missed)} segments.")
        return missed

    def get_missed_text(self, missed_segments: list[TranscriptSegment]) -> str:
        """Convert missed segments to plain text for LLM."""
        return "\n".join(
            f"{s.speaker}: {s.text}" for s in missed_segments
        )

    def check_name_mention(self, text: str, user_name: str) -> bool:
        """Check if user's name was mentioned (for ghost mode alert)."""
        return user_name.lower() in text.lower()

    # ===== COMPRESSED TIMELINE =====

    async def maybe_compress(self):
        """
        Called periodically. If 60+ seconds since last compression,
        summarize the accumulated buffer into one sentence.
        """
        now = time.time()
        if now - self._last_compression_time < COMPRESSED_TIMELINE_INTERVAL:
            return
        if not self._compression_buffer:
            return

        text = "\n".join(
            f"{s.speaker}: {s.text}" for s in self._compression_buffer
        )

        summary = await call_groq(
            prompt=f"Summarize this meeting segment in ONE sentence (under 25 words):\n\n{text}",
            system_prompt="You are a meeting summarizer. Output only the summary sentence, nothing else.",
            max_tokens=50,
        )

        if summary:
            self.compressed_timeline.append(summary.strip())
            print(f"[TIMELINE] Added: {summary.strip()[:80]}...")

        self._compression_buffer = []
        self._last_compression_time = now

    # ===== INTERNAL HELPERS =====

    def _estimate_tokens(self, text: str) -> int:
        """Rough token estimate: ~4 chars per token."""
        return len(text) // 4

    def _trim_rolling_buffer(self):
        """Remove oldest segments until under token limit."""
        while self.rolling_buffer_tokens > ROLLING_BUFFER_MAX_TOKENS and self.rolling_buffer:
            removed = self.rolling_buffer.pop(0)
            self.rolling_buffer_tokens -= self._estimate_tokens(removed.text)

    def reset(self):
        """Reset for a new meeting."""
        self.rolling_buffer = []
        self.rolling_buffer_tokens = 0
        self.session_transcript = []
        self.compressed_timeline = []
        self._compression_buffer = []
        self._last_compression_time = time.time()
        self.ghost = GhostState()
        self.detected_decisions = []
        self.meeting_name = ""
        self.meeting_start_time = None
        self.participants = []
        self.campaign = None
        self.tone_preference = None

