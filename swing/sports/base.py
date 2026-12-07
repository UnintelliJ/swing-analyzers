"""What a sport plugs into the pipeline (golf now, hockey later)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from swing.domain.body import Handedness
from swing.domain.coaching import DrillLibrary
from swing.domain.diagnosis import FaultDefinition
from swing.domain.metrics import MetricDefinition, MetricValue
from swing.domain.phases import PhaseTimeline
from swing.domain.pose import PoseTrack
from swing.domain.records import CameraView, Sport


class AnalysisError(Exception):
    """The video was readable but we couldn't analyze it. The message is user-facing."""


@dataclass(frozen=True)
class AthleteContext:
    """What analysis needs to know about the person and the camera."""

    handedness: Handedness
    height_cm: float | None
    view: CameraView | None = None  # None = detect it from the video


@dataclass(frozen=True)
class SwingAnalysis:
    """One swing found in a recording. Frames are recording frame indexes."""

    start_frame: int
    end_frame: int  # exclusive
    timeline: PhaseTimeline
    metrics: tuple[MetricValue, ...]

    def __post_init__(self) -> None:
        if not 0 <= self.start_frame < self.end_frame:
            raise ValueError(f"bad swing range [{self.start_frame}, {self.end_frame})")
        first, last = self.timeline.items()[0][1], self.timeline.items()[-1][1]
        if not (self.start_frame <= first and last < self.end_frame):
            raise ValueError("timeline falls outside the swing's frame range")


@dataclass(frozen=True)
class RecordingAnalysis:
    """Everything found in one recording."""

    view: CameraView
    view_detected: bool  # True if we worked out the view rather than being told
    swings: tuple[SwingAnalysis, ...]


@dataclass(frozen=True)
class PhaseInfo:
    key: str
    label: str
    description: str


class SportModule(Protocol):
    @property
    def sport(self) -> Sport: ...

    def phases(self) -> tuple[PhaseInfo, ...]:
        """All phases in chronological order, for display."""
        ...

    def phase_by_key(self, key: str) -> Enum:
        """Raises KeyError for an unknown key."""
        ...

    def metric_definitions(self) -> tuple[MetricDefinition, ...]: ...

    def fault_definitions(self) -> tuple[FaultDefinition, ...]: ...

    def timing_plausibility(self, analysis: RecordingAnalysis, fps: float) -> float:
        """0-1: how much the swings' timing at this fps looks like real-time human motion."""
        ...

    def drill_library(self) -> DrillLibrary: ...

    def analyze(self, track: PoseTrack, athlete: AthleteContext) -> RecordingAnalysis:
        """Find and measure every swing in a cleaned track.

        Raises:
            AnalysisError: if the track can't be analyzed (no swing found,
                body not visible); the message is shown to the user.
        """
        ...
