"""Progress across sessions: trends, what changed, fault frequency, drill effects.

Pure functions over swing details (each already carries its derived
findings), so they're easy to test and recompute on every read.

"What changed" compares the latest session with the earlier ones. A change
only counts when it's big relative to the golfer's own swing-to-swing
spread (a robust SD), with at least MIN_GROUP swings on each side; it's
"better" when the median moved closer to the typical range.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

import numpy as np

from swing.domain.diagnosis import FaultDefinition
from swing.domain.metrics import Range
from swing.domain.records import CameraView
from swing.services import SwingDetail
from swing.sports.base import SportModule

MIN_GROUP = 3            # swings needed on each side of a comparison
BASELINE_LIMIT = 40      # most recent earlier swings used as the baseline
SIGNIFICANT_SPREADS = 0.5  # |change| must exceed this many robust SDs


class Verdict(Enum):
    BETTER = "better"
    WORSE = "worse"
    STEADY = "steady"


@dataclass(frozen=True)
class SessionInfo:
    id: int
    started_at: datetime
    location: str | None
    swings: int  # in the selected view


@dataclass(frozen=True)
class Point:
    swing_id: int
    session_id: int
    value: float
    confidence: float
    club: str | None
    outcome: str | None


@dataclass(frozen=True)
class SessionMedian:
    session_id: int
    median: float
    swings: int


@dataclass(frozen=True)
class Change:
    baseline: float
    recent: float
    delta: float
    spread: float
    verdict: Verdict
    baseline_swings: int
    recent_swings: int


@dataclass(frozen=True)
class MetricTrend:
    key: str
    points: tuple[Point, ...]          # chronological
    sessions: tuple[SessionMedian, ...]
    change: Change | None              # latest session vs earlier ones


@dataclass(frozen=True)
class FaultRate:
    key: str
    by_session: tuple[tuple[int, int, int], ...]  # (session_id, swings with the fault, swings)
    overall: float                                 # share of all swings in the view, 0-1


@dataclass(frozen=True)
class Progress:
    view: CameraView
    views: tuple[tuple[CameraView, int], ...]  # swings per view, for the view picker
    sessions: tuple[SessionInfo, ...]          # chronological, only those with swings in the view
    metrics: tuple[MetricTrend, ...]
    faults: tuple[FaultRate, ...]              # most frequent first
    outcomes: tuple[tuple[str, int], ...]      # most common first


@dataclass(frozen=True)
class DrillEffect:
    metric_key: str
    before: float | None
    after: float | None
    before_swings: int
    after_swings: int
    verdict: Verdict | None  # None until there are enough swings on both sides


def chronological(details: Iterable[SwingDetail]) -> list[SwingDetail]:
    return sorted(details, key=lambda d: (d.session.started_at, d.recording.id, d.swing.index))


def default_view(details: Sequence[SwingDetail]) -> CameraView:
    counts = Counter(d.recording.capture.camera_view for d in details if d.recording.capture.camera_view)
    return counts.most_common(1)[0][0] if counts else CameraView.DTL


def progress(details: Sequence[SwingDetail], module: SportModule, view: CameraView) -> Progress:
    ordered = chronological(details)
    views = Counter(d.recording.capture.camera_view for d in ordered if d.recording.capture.camera_view)
    in_view = [d for d in ordered if d.recording.capture.camera_view is view]

    session_order: list[int] = []
    sessions: dict[int, SessionInfo] = {}
    for d in in_view:
        s = d.session
        if s.id not in sessions:
            session_order.append(s.id)
        count = sessions[s.id].swings + 1 if s.id in sessions else 1
        sessions[s.id] = SessionInfo(s.id, s.started_at, s.location, count)

    metrics = []
    for definition in module.metric_definitions():
        if not definition.applies_to(view):
            continue
        points = tuple(
            Point(d.swing.id, d.session.id, m.value, m.confidence, d.recording.capture.club,
                  d.swing.shot_outcome.value if d.swing.shot_outcome else None)
            for d in in_view for m in d.metrics if m.key == definition.key
        )
        if not points:
            continue
        metrics.append(MetricTrend(definition.key, points, _session_medians(points, session_order),
                                   _latest_change(points, session_order, definition.typical)))

    faults = []
    for fault in module.fault_definitions():
        if view not in fault.views:
            continue
        by_session = []
        hits = 0
        for session_id in session_order:
            swings = [d for d in in_view if d.session.id == session_id]
            with_fault = sum(any(f.key == fault.key and f.is_confident for f in d.findings) for d in swings)
            hits += with_fault
            by_session.append((session_id, with_fault, len(swings)))
        if hits:
            faults.append(FaultRate(fault.key, tuple(by_session), hits / len(in_view)))
    faults.sort(key=lambda f: -f.overall)

    outcomes = Counter(d.swing.shot_outcome.value for d in in_view if d.swing.shot_outcome)
    return Progress(
        view=view,
        views=tuple(sorted(views.items(), key=lambda kv: -kv[1])),
        sessions=tuple(sessions[i] for i in session_order),
        metrics=tuple(metrics),
        faults=tuple(faults),
        outcomes=tuple(outcomes.most_common()),
    )


def compare(baseline: Sequence[float], recent: Sequence[float], typical: Range | None) -> Change | None:
    """Did the median move meaningfully, and toward or away from the typical range?"""
    if len(baseline) < MIN_GROUP or len(recent) < MIN_GROUP:
        return None
    b, r = np.asarray(baseline, float), np.asarray(recent, float)
    base_med, recent_med = float(np.median(b)), float(np.median(r))
    deviations = np.concatenate([b - base_med, r - recent_med])
    spread = 1.4826 * float(np.median(np.abs(deviations)))  # robust SD (MAD)
    if typical is not None:
        spread = max(spread, 0.05 * (typical.high - typical.low))
    spread = max(spread, 1e-6)
    delta = recent_med - base_med
    verdict = Verdict.STEADY
    if abs(delta) >= SIGNIFICANT_SPREADS * spread and typical is not None:
        before, after = _distance(base_med, typical), _distance(recent_med, typical)
        if after < before - 0.1 * spread:
            verdict = Verdict.BETTER
        elif after > before + 0.1 * spread:
            verdict = Verdict.WORSE
    return Change(base_med, recent_med, delta, spread, verdict, len(b), len(r))


def drill_effects(started: datetime, fault: FaultDefinition | None, details: Sequence[SwingDetail],
                  module: SportModule) -> tuple[DrillEffect, ...]:
    """For each metric the fault is judged on: before vs since the drill was started."""
    if fault is None:
        return ()
    typical = {m.key: m.typical for m in module.metric_definitions()}
    effects = []
    for key in dict.fromkeys(rule.metric_key for rule in fault.rules):
        values = [(d.session.started_at, m.value) for d in chronological(details) for m in d.metrics if m.key == key]
        before = [v for when, v in values if when < started][-BASELINE_LIMIT:]
        after = [v for when, v in values if when >= started]
        change = compare(before, after, typical.get(key))
        effects.append(DrillEffect(
            key,
            float(np.median(before)) if before else None,
            float(np.median(after)) if after else None,
            len(before), len(after),
            change.verdict if change else None,
        ))
    return tuple(effects)


def _session_medians(points: Sequence[Point], order: Sequence[int]) -> tuple[SessionMedian, ...]:
    medians = []
    for session_id in order:
        values = [p.value for p in points if p.session_id == session_id]
        if values:
            medians.append(SessionMedian(session_id, float(np.median(values)), len(values)))
    return tuple(medians)


def _latest_change(points: Sequence[Point], order: Sequence[int], typical: Range | None) -> Change | None:
    present = [s for s in order if any(p.session_id == s for p in points)]
    if len(present) < 2:
        return None
    latest = present[-1]
    recent = [p.value for p in points if p.session_id == latest]
    baseline = [p.value for p in points if p.session_id != latest][-BASELINE_LIMIT:]
    return compare(baseline, recent, typical)


def _distance(value: float, typical: Range) -> float:
    if value < typical.low:
        return typical.low - value
    if value > typical.high:
        return value - typical.high
    return 0.0
