"""Metric definitions (what we measure) and values (what we measured)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from swing.domain.records import CameraView


class Unit(Enum):
    CM = "cm"
    DEGREES = "deg"
    MILLISECONDS = "ms"
    RATIO = "ratio"


class MetricGroup(Enum):
    """Grouping for display; order here is display order."""

    TEMPO = "tempo"
    HEAD = "head"
    BODY = "body"
    POSTURE = "posture"
    ARMS = "arms"


@dataclass(frozen=True)
class Range:
    low: float
    high: float

    def __post_init__(self) -> None:
        if not self.low <= self.high:
            raise ValueError(f"range low {self.low} > high {self.high}")

    def contains(self, value: float) -> bool:
        return self.low <= value <= self.high


@dataclass(frozen=True)
class MetricDefinition:
    """Everything the app knows about a metric except its value.

    Attributes:
        key: stable id, stored in the database. Never rename.
        sign_note: what a positive value means, e.g. "+ = toward target".
        typical: a heuristic "most good swings fall here" range, or None.
            These are NOT validated norms; the UI labels them as heuristics.
        phases: phase names the metric compares, for "show me" links.
    """

    key: str
    label: str
    unit: Unit
    group: MetricGroup
    views: frozenset[CameraView]
    description: str
    sign_note: str
    typical: Range | None
    phases: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.key or not self.key.replace("_", "").isalnum():
            raise ValueError(f"metric key must be snake_case alphanumerics, got {self.key!r}")
        if not self.views:
            raise ValueError(f"metric {self.key} applies to no camera view")

    def applies_to(self, view: CameraView) -> bool:
        return view in self.views


@dataclass(frozen=True)
class MetricValue:
    key: str
    value: float
    confidence: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.value):
            raise ValueError(f"metric {self.key} value must be finite, got {self.value}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"metric {self.key} confidence must be in [0, 1], got {self.confidence}")
