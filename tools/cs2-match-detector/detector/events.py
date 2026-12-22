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
        self.dedup_window_seconds = dedup_window_seconds
        self.disappearance_frames = disappearance_frames
        self.max_event_age_seconds = max_event_age_seconds
        self.event_log_dir = event_log_dir
        self._events: list[MatchEvent] = []
        self._active_event: Optional[MatchEvent] = None
        self._absent_frames = 0
        self._counter = 0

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

    def _within_dedup_window(self, now: float) -> bool:
        if self._active_event is None:
            return False
        return (now - self._active_event.started_at) < self.dedup_window_seconds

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
        """
        # Expire stale active event by age.
        if self._active_event is not None and self._active_event.status == "active":
            if now - self._active_event.started_at > self.max_event_age_seconds:
                self._active_event.mark_expired(now)
                self._log(self._active_event)
                self._active_event = None
                self._absent_frames = 0

        if detected:
            self._absent_frames = 0
            if self._active_event is None or self._active_event.status != "active":
                # Start a new event if none active, or the previous one
                # expired/invalidated and is outside the dedup window.
                if self._active_event is None or not self._within_dedup_window(now):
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
                else:
                    # Resume the existing event within the dedup window.
                    self._active_event.update_seen(now, confidence)
                    self._log(self._active_event)
            else:
                # Already active: update confidence/seen.
                self._active_event.update_seen(now, confidence)
                self._log(self._active_event)
        else:
            # Prompt not detected in this frame.
            if self._active_event is not None and self._active_event.status == "active":
                self._absent_frames += 1
                if self._absent_frames >= self.disappearance_frames:
                    self._active_event.mark_expired(now)
                    self._log(self._active_event)
                    self._active_event = None

        return self._active_event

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

    def status_summary(self) -> dict:
        active = self.get_active()
        return {
            "total_events": len(self._events),
            "active_event_id": active.event_id if active else None,
            "active_confidence": active.confidence if active else 0.0,
            "absent_frames": self._absent_frames,
        }
