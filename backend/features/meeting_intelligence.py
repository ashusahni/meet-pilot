"""
meeting_intelligence.py — Real-time Meeting Intelligence & Coaching.

Calculates meeting health, tracks speaker dominance, detects interruptions,
and provides campaign-specific coaching tips (e.g. Sales signals).
Runs entirely on rule-based logic and NLP heuristics (no LLM calls) to maintain
high performance and zero blocking of the transcript stream.
"""

import time
import re
from typing import Dict, Any, List

class MeetingIntelligence:
    def __init__(self, user_name: str):
        self.user_name = user_name
        self.reset()
        
        # Keywords for sales campaign signals
        self.pricing_keywords = ["price", "cost", "discount", "budget", "pricing", "expensive", "cheaper"]
        self.timeline_keywords = ["when", "timeline", "launch", "deadline", "schedule", "eta", "quick"]
        self.integration_keywords = ["integration", "api", "connect", "platform", "webhook", "ecosystem"]
        self.decision_keywords = ["decide", "decision", "agreed", "let's go with", "approved", "finalized"]

        # Advanced Analytics Keywords
        self.filler_keywords = [" um ", " uh ", " like ", " you know ", " basically ", " actually ", " literally "]
        self.positive_keywords = ["great", "awesome", "perfect", "love", "excited", "amazing", "good", "excellent"]
        self.negative_keywords = ["concern", "issue", "problem", "expensive", "confused", "worried", "bad", "terrible", "hard", "difficult"]


    def reset(self):
        """Reset all metrics for a new meeting."""
        self.start_time = time.time()
        self.speaker_stats: Dict[str, Dict[str, float]] = {}
        self.total_speech_seconds = 0.0
        
        self.last_speaker = None
        self.last_speech_end_time = 0.0
        self.interruptions_detected = 0
        self.current_streak_speaker = None
        self.current_streak_start = time.time()
        
        # Sales specific signals
        self.sales_signals = {
            "pricing": 0,
            "timeline": 0,
            "integration": 0
        }
        self.customer_interest_score = 0
        
        # Coaching state
        self.last_coaching_tip_time = 0.0
        self.last_decision_detected_time = time.time() # Track time since last decision
        
        # Accumulated alerts/events to broadcast
        self.pending_broadcasts = []

    def _estimate_duration(self, text: str) -> float:
        """Estimate speaking duration based on word count (roughly 150 wpm = 2.5 words/sec)."""
        words = len(text.split())
        return max(0.5, words / 2.5)

    def process_transcript(self, speaker: str, text: str, timestamp: float, campaign: Dict[str, Any] | None = None):
        """
        Process a new transcript chunk to update intelligence metrics.
        Always call this synchronously from the main transcript handler.
        """
        self.pending_broadcasts.clear()
        
        now = time.time()
        text_lower = text.lower()
        duration = self._estimate_duration(text)

        # 1. Update Speaker Stats
        if speaker not in self.speaker_stats:
             self.speaker_stats[speaker] = {
                 "speaking_seconds": 0.0, 
                 "last_spoke_timestamp": now,
                 "filler_words": 0,
                 "questions_asked": 0,
                 "longest_monologue": 0.0,
                 "sentiment_score": 0
             }
             
        self.speaker_stats[speaker]["speaking_seconds"] += duration
        self.speaker_stats[speaker]["last_spoke_timestamp"] = now
        self.total_speech_seconds += duration

        # 1b. Advanced Analytics Processing
        # Count questions
        if '?' in text_lower or any(q in text_lower for q in ["what do you think", "how should we", "make sense"]):
            self.speaker_stats[speaker]["questions_asked"] += 1

        # Count filler words
        for fw in self.filler_keywords:
            self.speaker_stats[speaker]["filler_words"] += text_lower.count(fw)

        # Basic Sentiment
        for pw in self.positive_keywords:
            if pw in text_lower: self.speaker_stats[speaker]["sentiment_score"] += 1
        for nw in self.negative_keywords:
            if nw in text_lower: self.speaker_stats[speaker]["sentiment_score"] -= 1

        # Monologue tracking
        if self.current_streak_speaker != speaker:
            if self.current_streak_speaker and self.current_streak_speaker in self.speaker_stats:
                streak = now - self.current_streak_start
                if streak > self.speaker_stats[self.current_streak_speaker]["longest_monologue"]:
                    self.speaker_stats[self.current_streak_speaker]["longest_monologue"] = streak
            self.current_streak_speaker = speaker
            self.current_streak_start = now
        else:
            streak = now - self.current_streak_start
            if streak > self.speaker_stats[speaker]["longest_monologue"]:
                self.speaker_stats[speaker]["longest_monologue"] = streak
            
            # Coach tip if monologue is too long (>90s)
            if streak > 90 and speaker == self.user_name and (now - self.last_coaching_tip_time) > 120:
                self.pending_broadcasts.append({
                    "type": "coach_tip",
                    "id": f"coach_monologue_{int(now)}",
                    "message": "You've been speaking continuously for over 90 seconds. Try asking a question to engage the room."
                })
                self.last_coaching_tip_time = now


        # 2. Interruption Detection
        # If the speaker changes and the gap is less than 1.0 seconds
        if self.last_speaker and self.last_speaker != speaker:
            gap = timestamp - self.last_speech_end_time
            if gap < 1.0 and gap >= 0:
                self.interruptions_detected += 1
                self.pending_broadcasts.append({
                    "type": "meeting_alert",
                    "id": f"interrupt_{int(now)}",
                    "message": f"Possible interruption ({self.last_speaker} → {speaker})",
                    "severity": "low"
                })
                
        self.last_speaker = speaker
        self.last_speech_end_time = timestamp + duration

        # 3. Decision detection tracking (for coaching)
        if any(kw in text_lower for kw in self.decision_keywords):
            self.last_decision_detected_time = now

        # 4. Campaign-specific logic (Sales)
        is_sales = campaign and campaign.get("campaign_type") == "sales"
        
        if is_sales and speaker != self.user_name: # Track signals from prospect
            found_signals = []
            
            if any(re.search(r'\b' + kw + r'\b', text_lower) for kw in self.pricing_keywords):
                self.sales_signals["pricing"] += 1
                found_signals.append("pricing")
                
                # Coacing Tip: Pricing concern
                if (now - self.last_coaching_tip_time) > 60: # Throttle coaching tips
                    self.pending_broadcasts.append({
                        "type": "coach_tip",
                        "id": f"coach_price_{int(now)}",
                        "message": "Pricing mentioned: Ensure you explain the value before discussing raw numbers."
                    })
                    self.last_coaching_tip_time = now
                    
            if any(re.search(r'\b' + kw + r'\b', text_lower) for kw in self.timeline_keywords):
                self.sales_signals["timeline"] += 1
                found_signals.append("timeline")
                
            if any(re.search(r'\b' + kw + r'\b', text_lower) for kw in self.integration_keywords):
                self.sales_signals["integration"] += 1
                found_signals.append("integration")

            if found_signals:
                # Recalculate interest score (simple heuristic: more signals = higher interest, cap at 100)
                total_signals = sum(self.sales_signals.values())
                self.customer_interest_score = min(100, 40 + (total_signals * 15))
                
                self.pending_broadcasts.append({
                    "type": "sales_signal",
                    "interest_score": self.customer_interest_score,
                    "signals": found_signals
                })


    def get_periodic_updates(self, campaign: Dict[str, Any] | None = None) -> List[Dict]:
        """
        Run every 20-30 seconds to emit health scores, silence alerts, and distribution.
        """
        updates = []
        now = time.time()
        
        if not self.speaker_stats:
            return updates

        # 1. Talk Distribution & Speaker Metrics
        distribution = {}
        speaker_metrics = {}
        for spkr, stats in self.speaker_stats.items():
            pct = 0
            if self.total_speech_seconds > 0:
                pct = int((stats["speaking_seconds"] / self.total_speech_seconds) * 100)
            distribution[spkr] = pct
            
            speaker_metrics[spkr] = {
                "filler_words": stats["filler_words"],
                "questions_asked": stats["questions_asked"],
                "longest_monologue": round(stats["longest_monologue"], 1),
                "sentiment_score": stats["sentiment_score"]
            }
            
        updates.append({
            "type": "meeting_health_update",
            "talk_distribution": distribution,
            "speaker_metrics": speaker_metrics
        })

        # 2. Silence Detection (hasn't spoken in 15 mins = 900 seconds)
        # Using 5 minutes (300s) for testing, as 15m is too long for typical demos
        silence_threshold = 300 
        silence_penalty = 0
        dominance_penalty = 0
        
        for spkr, stats in self.speaker_stats.items():
            time_since_spoken = now - stats["last_spoke_timestamp"]
            if time_since_spoken > silence_threshold:
                silence_penalty += 10
                updates.append({
                    "type": "meeting_alert",
                    "id": f"silence_{spkr}_{int(now)}",
                    "message": f"⚠️ {spkr} hasn't spoken in a while.",
                    "severity": "medium"
                })

        # 3. Dominance calculation
        user_pct = distribution.get(self.user_name, 0)
        if user_pct > 70:
            dominance_penalty = 20
            if (now - self.last_coaching_tip_time) > 120:
                updates.append({
                    "type": "coach_tip",
                    "id": f"coach_dom_{int(now)}",
                    "message": f"You are speaking {user_pct}% of the time. Pause and let others speak."
                })
                self.last_coaching_tip_time = now
        elif user_pct > 60:
            dominance_penalty = 10

        # 4. Long time no decision coaching
        if (now - self.last_decision_detected_time) > 600: # 10 minutes
            if (now - self.last_coaching_tip_time) > 120:
                updates.append({
                    "type": "coach_tip",
                    "id": f"coach_dec_{int(now)}",
                    "message": "It's been 10+ minutes without a clear decision. Consider summarizing and proposing next steps."
                })
                self.last_coaching_tip_time = now

        # 5. Meeting Health Score
        interruption_penalty = min(30, self.interruptions_detected * 2)
        
        health_score = 100 - dominance_penalty - interruption_penalty - silence_penalty
        health_score = max(0, min(100, health_score)) # Clamp between 0-100
        
        updates.append({
            "type": "meeting_health_score",
            "score": health_score
        })

        return updates

    def get_pending_broadcasts(self) -> List[Dict]:
        """Retrieve and clear broadcasts generated during the last transcript chunk."""
        bcast = list(self.pending_broadcasts)
        self.pending_broadcasts.clear()
        return bcast
