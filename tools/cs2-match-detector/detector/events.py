"""Event processing: confidence scoring, duplicate suppression, disappearance detection.

All state is held in memory only. Events are never persisted to disk unless the
caller explicitly configures an event-log directory (JSON lines, local only).
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class MatchEvent:
    """A detected Match Found event.

    Attributes:
        event_id: unique identifier (monotonic timestamp + counter).
        type: always ``"match_found"``.
        confidence: combined detection confidence (0..1).
        template_confidence: template match score (0..1).
        ocr_confidence: OCR confidence (0..1) or None.
        location: (x, y) of the match or None.
        started_at: monotonic timestamp when the event first began.
        last_seen_at: monotonic timestamp of the most recent confirming frame.
        expired_at: monotonic timestamp when the event was invalidated, or None.
        status: one of ``active``, ``expired``, ``invalidated``.
        frame_size: (width, height) of the frame where first detected.
    """

    event_id: str
    type: str = "match_found"
    confidence: float = 0.0
    template_confidence: float = 0.0
    ocr_confidence: Optional[float] = None
    location: Optional[tuple[int, int]] = None
    started_at: float = field(default_factory=time.monotonic)
    last_seen_at: float = field(default_factory=time.monotonic)
    expired_at: Optional[float] = None
    status: str = "active"
    frame_size: Optional[tuple[int, int]] = None

    def to_dict(self) -> dict:
        return asdict(self)

    def mark_expired(self, now: float) -> None:
        self.status = "expired"
        self.expired_at = now

    def update_seen(self, now: float, confidence: float) -> None:
        self.last_seen_at = now
        if confidence > self.confidence:
            self.confidence = confidence


class EventProcessor:
    """Tracks detected Match Found events across frames.

    Responsibilities:
    - Assign unique event IDs.
    - Deduplicate repeated detections of the same pending prompt within a
      time window (one event per pending prompt).
    - Invalidate (expire) an event when the prompt disappears from the screen.
    - Enforce maximum event age.
    """

    def __init__(
        self,
        dedup_window_seconds: float = 30.0,
        disappearance_frames: int = 3,
        max_event_age_seconds: float = 300.0,
        event_log_dir: Optional[str] = None,
    ):
        if dedup_window_seconds < 0:
            raise ValueError("dedup_window_seconds must be non-negative")
        if disappearance_frames < 1:
            raise ValueError("disappearance_frames must be at least 1")
        if max_event_age_seconds <= 0:
            raise ValueError("max_event_age_seconds must be positive")
        self.dedup_window_seconds = dedup_window_seconds
        self.disappearance_frames = disappearance_frames
        self.max_event_age_seconds = max_event_age_seconds
        self.event_log_dir = event_log_dir
        self._events: list[MatchEvent] = []
        self._active_event: Optional[MatchEvent] = None
        # Event that expired by max age while the prompt was still visible.
        # While this is set, detections of the same prompt must NOT create a
        # second event; the prompt must disappear (disappearance_frames
        # consecutive absent frames) before a new event may be created.
        self._suppressed_event: Optional[MatchEvent] = None
        # Monotonic deadline until which re-detection after an expiry is
        # suppressed (dedup cooldown). 0.0 means no cooldown is in effect.
        self._cooldown_until: float = 0.0
        self._absent_frames = 0
        self._counter = 0
        # Detections that were suppressed (max-age suppression or dedup
        # cooldown) instead of emitting a new event. Counted per frame.
        self._suppressed_detections = 0

    def _log(self, event: MatchEvent) -> None:
        if not self.event_log_dir:
            return
        try:
            os.makedirs(self.event_log_dir, exist_ok=True)
            path = os.path.join(self.event_log_dir, "events.jsonl")
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(event.to_dict()) + "\n")
        except Exception:
            # Logging must never break detection.
            pass

    def _new_event_id(self) -> str:
        self._counter += 1
        return f"match_found_{int(time.monotonic() * 1000)}_{self._counter}"

    def process(
        self,
        detected: bool,
        confidence: float,
        template_confidence: float,
        ocr_confidence: Optional[float],
        location: Optional[tuple[int, int]],
        frame_size: tuple[int, int],
        now: float,
    ) -> Optional[MatchEvent]:
        """Process one detection result.

        Returns the currently active MatchEvent (or None if no active event).
        Callers should treat a returned event with status ``active`` as a
        live Match Found prompt.

        Lifecycle: one event per pending prompt. A continuously visible
        prompt never spawns a second event — neither while it is active, nor
        after it expires by max age (suppression until the prompt has been
        absent for ``disappearance_frames`` consecutive frames), nor during
        the dedup cooldown that follows a disappearance expiry.
        """
        # Expire an over-age active event. If the prompt is still visible
        # in this frame, suppress re-emission until it disappears; if it
        # is already gone, start the dedup cooldown instead.
        if self._active_event is not None and self._active_event.status == "active":
            if now - self._active_event.started_at > self.max_event_age_seconds:
                expired = self._active_event
                expired.mark_expired(now)
                self._log(expired)
                self._active_event = None
                self._absent_frames = 0
                if detected:
                    self._suppressed_event = expired
                else:
                    self._cooldown_until = now + self.dedup_window_seconds

        if detected:
            self._absent_frames = 0
            if self._suppressed_event is not None:
                # Same prompt still visible after a max-age expiry: never
                # re-emit it as a new event.
                self._suppressed_detections += 1
                return None
            if now < self._cooldown_until:
                # Re-detection inside the dedup cooldown after an expiry:
                # suppress until the cooldown deadline passes.
                self._suppressed_detections += 1
                return None
            if self._active_event is not None:
                self._active_event.update_seen(now, confidence)
                return self._active_event
            event = MatchEvent(
                event_id=self._new_event_id(),
                confidence=confidence,
                template_confidence=template_confidence,
                ocr_confidence=ocr_confidence,
                location=location,
                started_at=now,
                last_seen_at=now,
                frame_size=frame_size,
            )
            self._events.append(event)
            self._active_event = event
            self._log(event)
            return self._active_event

        # Prompt not detected in this frame.
        if self._active_event is not None and self._active_event.status == "active":
            self._absent_frames += 1
            if self._absent_frames >= self.disappearance_frames:
                expired = self._active_event
                expired.mark_expired(now)
                self._log(expired)
                self._active_event = None
                self._absent_frames = 0
                self._cooldown_until = now + self.dedup_window_seconds
        elif self._suppressed_event is not None:
            self._absent_frames += 1
            if self._absent_frames >= self.disappearance_frames:
                # Prompt finally gone after a suppressed max-age expiry.
                self._suppressed_event = None
                self._absent_frames = 0
                self._cooldown_until = now + self.dedup_window_seconds
        return None

    def get_active(self) -> Optional[MatchEvent]:
        return self._active_event if (self._active_event and self._active_event.status == "active") else None

    def get_history(self) -> list[MatchEvent]:
        return list(self._events)

    def invalidate_all(self, now: float) -> None:
        """Force-invalidate any active event (e.g. on shutdown/pause)."""
        if self._active_event is not None and self._active_event.status == "active":
            self._active_event.mark_expired(now)
            self._log(self._active_event)
        self._active_event = None
        self._suppressed_event = None
        self._cooldown_until = 0.0
        self._absent_frames = 0

    def status_summary(self) -> dict:
        active = self.get_active()
        return {
            "total_events": len(self._events),
            "active_event_id": active.event_id if active else None,
            "active_confidence": active.confidence if active else 0.0,
            "absent_frames": self._absent_frames,
            "suppressed": self._suppressed_event is not None,
            "suppressed_detections": self._suppressed_detections,
            "cooldown_until": self._cooldown_until,
        }
