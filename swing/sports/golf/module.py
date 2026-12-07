"""GolfModule: the golf implementation of SportModule."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np

from swing.coaching.drills import load_drill_library
from swing.domain.body import Joint
from swing.domain.coaching import DrillLibrary
from swing.domain.diagnosis import FaultDefinition
from swing.domain.metrics import MetricDefinition
from swing.domain.phases import PhaseTimeline
from swing.domain.pose import PoseTrack
from swing.domain.records import CameraView, Sport
from swing.sports.base import AnalysisError, AthleteContext, PhaseInfo, RecordingAnalysis, SwingAnalysis
from swing.sports.golf.faults import GOLF_FAULTS
from swing.sports.golf.metrics import GOLF_METRICS, MeasureContext, compute_metrics
from swing.sports.golf.phases import GolfPhase, detect_phases
from swing.sports.golf.segmentation import find_swing_windows
from swing.sports.golf.signals import GolfSignals

# Context kept before address and after the finish in each swing clip.
PAD_S = 0.5
# Real-time durations of a full swing, as (typical seconds, spread as a log ratio).
# Downswings are remarkably consistent (~0.2-0.45 s); backswings vary more.
DOWNSWING_TYPICAL = (0.30, 0.35)
BACKSWING_TYPICAL = (0.85, 0.45)
DOWNSWING_WEIGHT = 0.7
# Shoulder + hip width at address, in shin lengths. Face-on the body is
# seen at full width (~0.6-0.9); down the line it's edge-on (~0.1-0.4).
FACE_ON_MIN_WIDTH = 0.5
DTL_MAX_WIDTH = 0.42


class GolfModule:
    """Stateless; safe to share between threads."""

    @property
    def sport(self) -> Sport:
        return Sport.GOLF

    def phases(self) -> tuple[PhaseInfo, ...]:
        return tuple(PhaseInfo(p.value, p.label, p.description) for p in GolfPhase)

    def phase_by_key(self, key: str) -> GolfPhase:
        try:
            return GolfPhase(key)
        except ValueError as exc:
            raise KeyError(key) from exc

    def metric_definitions(self) -> tuple[MetricDefinition, ...]:
        return tuple(m.definition for m in GOLF_METRICS)

    def fault_definitions(self) -> tuple[FaultDefinition, ...]:
        return GOLF_FAULTS

    def drill_library(self) -> DrillLibrary:
        return _golf_drills()

    def timing_plausibility(self, analysis: RecordingAnalysis, fps: float) -> float:
        timings = [d for d in (_durations(s.timeline, fps) for s in analysis.swings) if d is not None]
        if not timings:
            return 0.0
        backs, downs = zip(*timings, strict=True)
        return _timing_score(float(np.median(backs)), float(np.median(downs)))

    def analyze(self, track: PoseTrack, athlete: AthleteContext) -> RecordingAnalysis:
        signals = GolfSignals.from_track(track, athlete.handedness)
        timelines = []
        for window in find_swing_windows(signals):
            timeline = detect_phases(signals, window)
            if timeline is not None:
                timelines.append((window, timeline))
        if not timelines:
            raise AnalysisError(
                "No full swing found. Check the whole body is in frame and the clip includes "
                "the takeaway through the follow-through."
            )

        view = athlete.view
        if view is None:
            view = detect_camera_view(signals, timelines[0][1].frame(GolfPhase.P1))

        pad = track.seconds_to_frames(PAD_S)
        swings = []
        for window, timeline in timelines:
            timeline = _discount_implausible_timing(timeline, track.fps)
            context = MeasureContext(signals, timeline, view, athlete.height_cm)
            frames = [f for _, f in timeline.items()]
            start = max(window.start, frames[0] - pad)
            end = min(window.end, frames[-1] + pad + 1)
            swings.append(SwingAnalysis(start, end, timeline, compute_metrics(context)))
        return RecordingAnalysis(view, athlete.view is None, tuple(swings))


def _durations(timeline: PhaseTimeline[GolfPhase], fps: float) -> tuple[float, float] | None:
    """(backswing, downswing) in seconds, or None if the key phases are missing."""
    if not timeline.has(GolfPhase.P1, GolfPhase.P4, GolfPhase.P7):
        return None
    back = (timeline.frame(GolfPhase.P4) - timeline.frame(GolfPhase.P1)) / fps
    down = (timeline.frame(GolfPhase.P7) - timeline.frame(GolfPhase.P4)) / fps
    return back, down


def _timing_score(back: float, down: float) -> float:
    down_score = _closeness(down, *DOWNSWING_TYPICAL)
    back_score = _closeness(back, *BACKSWING_TYPICAL)
    return down_score**DOWNSWING_WEIGHT * back_score ** (1 - DOWNSWING_WEIGHT)


def _discount_implausible_timing(timeline: PhaseTimeline[GolfPhase], fps: float) -> PhaseTimeline[GolfPhase]:
    """Lower the confidence of a swing whose rhythm isn't humanly possible.

    A backswing shorter than the downswing, or durations far outside human
    timing, almost always means the phases are wrong. A common cause is a
    slow-mo export that switches back to normal speed partway through.
    """
    timing = _durations(timeline, fps)
    if timing is None:
        return timeline
    back, down = timing
    score = 0.1 if back <= down else _timing_score(back, down)
    return PhaseTimeline(dict(timeline.items()), timeline.confidence * (0.4 + 0.6 * score))


def _closeness(seconds: float, typical: float, log_spread: float) -> float:
    """1 at the typical duration, falling off on a log scale (2x too slow is as bad as 2x too fast)."""
    if seconds <= 0:
        return 0.0
    z = np.log(seconds / typical) / log_spread
    return float(np.exp(-0.5 * z * z))


@cache
def _golf_drills() -> DrillLibrary:
    # Loaded once (flyweight); DrillLibrary is immutable so sharing is safe.
    return load_drill_library(Path(__file__).with_name("drills.toml"))


def detect_camera_view(signals: GolfSignals, address: int) -> CameraView:
    """Face-on or down the line, from how wide the body looks at address.

    Ambiguous widths (between the thresholds) go to whichever threshold is
    nearer; the user can always override the view at upload.
    """
    track = signals.track
    frames = slice(max(0, address - 3), address + 4)
    widths = []
    for left, right in ((Joint.LEFT_SHOULDER, Joint.RIGHT_SHOULDER), (Joint.LEFT_HIP, Joint.RIGHT_HIP)):
        widths.append(np.abs(track.xy(left)[frames, 0] - track.xy(right)[frames, 0]))
    width = float(np.nanmedian(np.concatenate(widths))) / signals.shin_px
    if not np.isfinite(width):
        return CameraView.FACE_ON
    if width >= FACE_ON_MIN_WIDTH:
        return CameraView.FACE_ON
    if width <= DTL_MAX_WIDTH:
        return CameraView.DTL
    midpoint = (FACE_ON_MIN_WIDTH + DTL_MAX_WIDTH) / 2
    return CameraView.FACE_ON if width > midpoint else CameraView.DTL
