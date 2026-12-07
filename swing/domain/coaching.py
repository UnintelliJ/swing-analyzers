"""Drills and coaching reports.

CoachingReport is the one shape every coach produces: the rule-based coach
now, and Claude (in-app or via Claude Code) in Phase 3, so the UI has a
single renderer.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from swing.domain.diagnosis import BodyRegion


class DrillSetting(Enum):
    RANGE = "range"        # needs balls and a range or net
    HOME = "home"          # no ball needed
    ANYWHERE = "anywhere"


@dataclass(frozen=True)
class Drill:
    key: str
    name: str
    summary: str
    steps: tuple[str, ...]
    feel: str              # the sensation to look for
    success: str           # how you know it's working
    equipment: tuple[str, ...]
    reps: str
    setting: DrillSetting

    def __post_init__(self) -> None:
        if not self.key.replace("_", "").isalnum():
            raise ValueError(f"drill key must be snake_case, got {self.key!r}")
        if not self.name.strip() or not self.summary.strip():
            raise ValueError(f"drill {self.key} needs a name and summary")
        if not self.steps:
            raise ValueError(f"drill {self.key} has no steps")


class DrillLibrary:
    """Read-only collection of drills, keyed by drill key."""

    def __init__(self, drills: Iterable[Drill]) -> None:
        by_key: dict[str, Drill] = {}
        for drill in drills:
            if drill.key in by_key:
                raise ValueError(f"duplicate drill key {drill.key!r}")
            by_key[drill.key] = drill
        self._drills: Mapping[str, Drill] = MappingProxyType(by_key)

    def __contains__(self, key: object) -> bool:
        return key in self._drills

    def __len__(self) -> int:
        return len(self._drills)

    def get(self, key: str) -> Drill:
        """Raises KeyError for an unknown drill."""
        return self._drills[key]

    def all(self) -> tuple[Drill, ...]:
        return tuple(self._drills.values())


class ReportSource(Enum):
    RULES = "rules"
    CLAUDE_API = "claude_api"
    CLAUDE_CODE = "claude_code"


@dataclass(frozen=True)
class DrillPick:
    """A recommended drill: a library drill by key, or a custom one Claude wrote."""

    fault_key: str | None
    reason: str
    drill_key: str | None = None
    custom: Drill | None = None
    reps: str | None = None  # overrides the drill's default reps

    def __post_init__(self) -> None:
        if (self.drill_key is None) == (self.custom is None):
            raise ValueError("a drill pick needs exactly one of drill_key or custom")


class ObservationSeverity(Enum):
    INFO = "info"
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"


class Confidence(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True)
class Observation:
    """Something seen at one phase, optionally pinned to a spot on the frame."""

    phase: str
    finding: str
    regions: tuple[BodyRegion, ...]
    point: tuple[float, float] | None  # normalized (x, y) in the frame, 0-1, y down
    severity: ObservationSeverity
    confidence: Confidence

    def __post_init__(self) -> None:
        if self.point is not None and not all(0.0 <= v <= 1.0 for v in self.point):
            raise ValueError(f"observation point must be inside the frame, got {self.point}")


class Verdict(Enum):
    AGREE = "agree"
    DISAGREE = "disagree"
    UNSURE = "unsure"


@dataclass(frozen=True)
class RuleVerdict:
    """Claude's second opinion on one rule-based finding."""

    fault_key: str
    verdict: Verdict
    note: str


@dataclass(frozen=True)
class CoachingReport:
    """The one shape every coach produces. Rule reports leave the Claude-only fields empty."""

    source: ReportSource
    headline: str
    priority_fault: str | None     # library fault key of the one thing to fix first
    priority_reason: str
    drills: tuple[DrillPick, ...]  # in the order to practise them
    strengths: tuple[str, ...]
    caveats: tuple[str, ...]
    priority_name: str | None = None   # Claude may name a priority outside the fault library
    priority_phase: str | None = None
    root_cause: str | None = None
    observations: tuple[Observation, ...] = ()
    rule_verdicts: tuple[RuleVerdict, ...] = ()
    practice_plan: tuple[str, ...] = ()
    film_next: tuple[str, ...] = ()
