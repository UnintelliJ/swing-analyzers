"""Stored records: golfers, practice sessions, recordings and swings.

A *recording* is one uploaded video. Analysis finds one or more *swings*
inside it (auto-split), each a frame range of that recording.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from swing.domain.body import Handedness


class Sport(Enum):
    GOLF = "golf"
    HOCKEY = "hockey"


class CameraView(Enum):
    FACE_ON = "face_on"
    DTL = "dtl"  # down the line

    @property
    def label(self) -> str:
        return "Face-on" if self is CameraView.FACE_ON else "Down the line"


class RecordingStatus(Enum):
    """Life cycle: PENDING -> PROCESSING -> ANALYZED | FAILED; FAILED -> PENDING on retry."""

    PENDING = "pending"
    PROCESSING = "processing"
    ANALYZED = "analyzed"
    FAILED = "failed"


class ShotOutcome(Enum):
    """What the ball did. The strongest clue for cause vs. symptom."""

    GOOD = "good"
    SLICE = "slice"
    HOOK = "hook"
    PUSH = "push"
    PULL = "pull"
    FAT = "fat"
    THIN = "thin"
    TOP = "top"
    SHANK = "shank"
    WHIFF = "whiff"


def _require_text(value: str, field: str, max_len: int) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field} must not be blank")
    if len(stripped) > max_len:
        raise ValueError(f"{field} must be at most {max_len} characters")
    return stripped


@dataclass(frozen=True)
class ProfileDraft:
    """A golfer profile before it's stored (no id yet)."""

    name: str
    handedness: Handedness
    height_cm: float | None = None
    handicap: float | None = None
    typical_miss: str | None = None
    goals: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _require_text(self.name, "name", 80))
        if self.height_cm is not None and not 80 <= self.height_cm <= 250:
            raise ValueError("height_cm must be between 80 and 250")
        if self.handicap is not None and not -10 <= self.handicap <= 54:
            raise ValueError("handicap must be between -10 and 54")


@dataclass(frozen=True)
class Profile:
    id: int
    draft: ProfileDraft
    created_at: datetime

    @property
    def name(self) -> str:
        return self.draft.name

    @property
    def handedness(self) -> Handedness:
        return self.draft.handedness


@dataclass(frozen=True)
class Session:
    id: int
    profile_id: int
    sport: Sport
    started_at: datetime
    location: str | None
    notes: str | None


@dataclass(frozen=True)
class CaptureSettings:
    """How a recording was filmed; chosen by the user at upload."""

    camera_view: CameraView | None  # None = detect from the video
    club: str | None = None
    # Real-time fps when the file's fps is wrong, e.g. a slow-mo clip
    # exported at 30 fps that was really filmed at 240.
    fps_override: float | None = None

    def __post_init__(self) -> None:
        if self.fps_override is not None and not 1 <= self.fps_override <= 2000:
            raise ValueError("fps_override must be between 1 and 2000")


@dataclass(frozen=True)
class VideoInfo:
    fps: float
    frame_count: int
    width: int
    height: int


@dataclass(frozen=True)
class Recording:
    id: int
    session_id: int
    capture: CaptureSettings
    original_name: str
    status: RecordingStatus
    error: str | None
    video: VideoInfo | None  # known once analysis has run
    created_at: datetime
    view_detected: bool = False  # camera view was worked out from the video
    slowmo_factor: float = 1.0   # detected slow-down of an exported slo-mo; 1 = real time

    @property
    def effective_fps(self) -> float | None:
        """Real-time frames per second: what all timing is measured in."""
        if self.capture.fps_override is not None:
            return self.capture.fps_override
        return self.video.fps * self.slowmo_factor if self.video else None


@dataclass(frozen=True)
class Swing:
    id: int
    recording_id: int
    index: int  # 0-based order within the recording
    start_frame: int
    end_frame: int  # exclusive
    phase_confidence: float
    shot_outcome: ShotOutcome | None
    feel_note: str | None
