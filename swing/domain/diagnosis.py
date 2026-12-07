"""Faults: what's wrong with a swing, and how we detect it from metrics.

A fault is data (FaultDefinition) plus one or more threshold rules on
metrics. Findings are derived from a swing's stored metrics whenever
they're needed, never stored, so changing a threshold can't leave stale
diagnoses behind.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum

from swing.domain.body import BodyPart, Handedness, Joint, Role
from swing.domain.metrics import MetricValue
from swing.domain.records import CameraView, ShotOutcome

# Below this metric confidence a rule doesn't fire: too likely to be noise.
MIN_RULE_CONFIDENCE = 0.25
# Findings below this confidence are shown as "possible", not asserted.
CONFIDENT_FINDING = 0.45


class BodyRegion(Enum):
    """Parts of the body a fault is about; resolved to joints per golfer."""

    HEAD = "head"
    SHOULDERS = "shoulders"
    SPINE = "spine"
    LEAD_ARM = "lead_arm"
    TRAIL_ARM = "trail_arm"
    HANDS = "hands"
    PELVIS = "pelvis"
    LEAD_LEG = "lead_leg"
    TRAIL_LEG = "trail_leg"

    def joints(self, handedness: Handedness) -> tuple[Joint, ...]:
        def side(role: Role, *parts: BodyPart) -> tuple[Joint, ...]:
            return tuple(handedness.joint(p, role) for p in parts)

        both = lambda *parts: side(Role.LEAD, *parts) + side(Role.TRAIL, *parts)  # noqa: E731
        match self:
            case BodyRegion.HEAD:
                return (Joint.NOSE, Joint.LEFT_EAR, Joint.RIGHT_EAR)
            case BodyRegion.SHOULDERS:
                return both(BodyPart.SHOULDER)
            case BodyRegion.SPINE:
                return both(BodyPart.SHOULDER, BodyPart.HIP)
            case BodyRegion.LEAD_ARM:
                return side(Role.LEAD, BodyPart.SHOULDER, BodyPart.ELBOW, BodyPart.WRIST)
            case BodyRegion.TRAIL_ARM:
                return side(Role.TRAIL, BodyPart.SHOULDER, BodyPart.ELBOW, BodyPart.WRIST)
            case BodyRegion.HANDS:
                return both(BodyPart.WRIST)
            case BodyRegion.PELVIS:
                return both(BodyPart.HIP)
            case BodyRegion.LEAD_LEG:
                return side(Role.LEAD, BodyPart.HIP, BodyPart.KNEE, BodyPart.ANKLE)
            case BodyRegion.TRAIL_LEG:
                return side(Role.TRAIL, BodyPart.HIP, BodyPart.KNEE, BodyPart.ANKLE)


class Guide(Enum):
    """Reference lines drawn from the address position (drawn by the UI)."""

    HEAD_BOX = "head_box"            # circle around the head at address
    HEAD_LINE = "head_line"          # face-on: vertical line through the head at address
    HIP_LINES = "hip_lines"          # face-on: vertical lines at each hip at address
    SPINE_LINE = "spine_line"        # spine angle at address, extended
    BUTT_LINE = "butt_line"          # down the line: vertical line through the hips at address
    HAND_CHECKPOINT = "hand_checkpoint"  # down the line: where the hands were at P2


class Direction(Enum):
    ABOVE = "above"
    BELOW = "below"


class Severity(Enum):
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"

    @classmethod
    def from_score(cls, score: float) -> Severity:
        if score >= 0.85:
            return cls.SEVERE
        if score >= 0.6:
            return cls.MODERATE
        return cls.MILD


@dataclass(frozen=True)
class ThresholdRule:
    """Fires when a metric is past `onset`; fully severe at `severe`.

    For ABOVE rules severe > onset; for BELOW rules severe < onset.
    """

    metric_key: str
    direction: Direction
    onset: float
    severe: float

    def __post_init__(self) -> None:
        if self.direction is Direction.ABOVE and not self.severe > self.onset:
            raise ValueError(f"{self.metric_key}: ABOVE rule needs severe > onset")
        if self.direction is Direction.BELOW and not self.severe < self.onset:
            raise ValueError(f"{self.metric_key}: BELOW rule needs severe < onset")

    def score(self, value: float) -> float | None:
        """None if the value isn't past onset; otherwise 0.4 (just past) to 1.0 (at or past severe)."""
        past = value - self.onset if self.direction is Direction.ABOVE else self.onset - value
        if past <= 0:
            return None
        span = abs(self.severe - self.onset)
        return 0.4 + 0.6 * min(past / span, 1.0)


@dataclass(frozen=True)
class FaultDefinition:
    """Everything the app knows about a fault except whether a swing has it.

    Attributes:
        phase: the phase where it's easiest to see (where "show me" jumps).
        rules: any one firing means the fault is present; the worst sets severity.
        focus: body regions to highlight.
        drills: drill keys, best first.
        causes: misses this fault commonly produces (for ball-flight matching).
        priority: 1-3, how far upstream it usually is. Setup and pivot faults
            (3) cause arm and timing faults (1-2), so they're worth fixing first.
    """

    key: str
    name: str
    summary: str
    why_it_matters: str
    phase: str
    views: frozenset[CameraView]
    rules: tuple[ThresholdRule, ...]
    focus: tuple[BodyRegion, ...]
    guides: tuple[Guide, ...]
    drills: tuple[str, ...]
    causes: tuple[ShotOutcome, ...]
    priority: int

    def __post_init__(self) -> None:
        if not self.rules:
            raise ValueError(f"fault {self.key} has no rules")
        if not self.views:
            raise ValueError(f"fault {self.key} applies to no camera view")
        if not 1 <= self.priority <= 3:
            raise ValueError(f"fault {self.key} priority must be 1-3")
        if not self.drills:
            raise ValueError(f"fault {self.key} has no drills")


@dataclass(frozen=True)
class Evidence:
    """One rule that fired: the measured value and the threshold it crossed."""

    metric_key: str
    value: float
    onset: float
    direction: Direction


@dataclass(frozen=True)
class FaultFinding:
    key: str
    score: float  # 0.4-1.0, see ThresholdRule.score
    confidence: float
    evidence: tuple[Evidence, ...]  # strongest first

    @property
    def severity(self) -> Severity:
        return Severity.from_score(self.score)

    @property
    def is_confident(self) -> bool:
        return self.confidence >= CONFIDENT_FINDING


def detect_faults(
    definitions: Iterable[FaultDefinition],
    metrics: Mapping[str, MetricValue],
    view: CameraView,
) -> tuple[FaultFinding, ...]:
    """Every fault whose rules fire on these metrics, most serious first.

    A pure function of the metrics, so it can run on any stored swing.
    """
    findings = []
    for fault in definitions:
        if view not in fault.views:
            continue
        fired: list[tuple[float, float, Evidence]] = []
        for rule in fault.rules:
            metric = metrics.get(rule.metric_key)
            if metric is None or metric.confidence < MIN_RULE_CONFIDENCE:
                continue
            score = rule.score(metric.value)
            if score is not None:
                fired.append((score, metric.confidence,
                              Evidence(rule.metric_key, metric.value, rule.onset, rule.direction)))
        if fired:
            fired.sort(key=lambda f: f[0] * f[1], reverse=True)
            score, confidence, _ = fired[0]
            findings.append(FaultFinding(fault.key, score, confidence, tuple(f[2] for f in fired)))
    findings.sort(key=lambda f: f.score * f.confidence, reverse=True)
    return tuple(findings)
