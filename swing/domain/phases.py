"""PhaseTimeline: where each phase of one swing happens."""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from types import MappingProxyType


class PhaseTimeline[P: Enum]:
    """Frame index of each detected phase, for one swing.

    The phase enum's declaration order is chronological order. Not every
    phase has to be detected (a short backswing never reaches some
    positions), but the ones that are present must be in order.

    Invariants:
        - all phases belong to the same enum;
        - frame indexes are >= 0 and non-decreasing in phase order
          (two phases can share a frame at low frame rates);
        - 0 <= confidence <= 1.
    """

    __slots__ = ("_confidence", "_frames", "_phase_type")

    def __init__(self, frames: Mapping[P, int], confidence: float) -> None:
        """Raises ValueError if the invariants above don't hold."""
        if not frames:
            raise ValueError("a timeline needs at least one phase")
        phase_types = {type(p) for p in frames}
        if len(phase_types) != 1:
            raise ValueError(f"phases must come from one enum, got {phase_types}")
        if not 0.0 <= confidence <= 1.0:
            raise ValueError(f"confidence must be in [0, 1], got {confidence}")
        phase_type = phase_types.pop()
        ordered = {p: int(frames[p]) for p in phase_type if p in frames}
        previous = -1
        for phase, frame in ordered.items():
            if frame < 0:
                raise ValueError(f"{phase.name} has negative frame {frame}")
            if frame < previous:
                raise ValueError(f"{phase.name} at frame {frame} comes before an earlier phase")
            previous = frame
        self._phase_type: type[P] = phase_type
        self._frames: Mapping[P, int] = MappingProxyType(ordered)
        self._confidence = float(confidence)

    @property
    def confidence(self) -> float:
        return self._confidence

    @property
    def phase_type(self) -> type[P]:
        return self._phase_type

    def frame(self, phase: P) -> int:
        """Frame of a phase. Raises KeyError if it wasn't detected."""
        return self._frames[phase]

    def get(self, phase: P) -> int | None:
        return self._frames.get(phase)

    def has(self, *phases: P) -> bool:
        return all(p in self._frames for p in phases)

    def items(self) -> tuple[tuple[P, int], ...]:
        """(phase, frame) pairs in chronological order."""
        return tuple(self._frames.items())

    def shifted(self, offset: int) -> PhaseTimeline[P]:
        """Same phases with every frame moved by offset (e.g. to recording frames)."""
        return PhaseTimeline({p: f + offset for p, f in self._frames.items()}, self._confidence)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PhaseTimeline):
            return NotImplemented
        return dict(self._frames) == dict(other._frames) and self._confidence == other._confidence

    def __hash__(self) -> int:
        return hash((tuple(self._frames.items()), self._confidence))

    def __repr__(self) -> str:
        inner = ", ".join(f"{p.name}={f}" for p, f in self._frames.items())
        return f"PhaseTimeline({inner}, confidence={self._confidence:.2f})"
