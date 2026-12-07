"""RuleCoach: turns fault findings into a prioritized, plain-language report.

Ranking: severity x confidence, weighted toward upstream faults (setup and
pivot before arms and timing), and boosted when the fault commonly causes
the miss the golfer tagged. The rule coach never guesses beyond the
findings; deeper cause-and-effect reasoning is Claude's job (Phase 3).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from swing.domain.coaching import CoachingReport, DrillLibrary, DrillPick, ReportSource
from swing.domain.diagnosis import FaultDefinition, FaultFinding
from swing.domain.metrics import MetricDefinition, MetricValue, Unit
from swing.domain.records import ShotOutcome

OUTCOME_BOOST = 1.4
PRIORITY_WEIGHT = 0.25
MAX_DRILLS = 4
DRILLS_FOR_PRIORITY = 2
MAX_STRENGTHS = 4
STRENGTH_MIN_CONFIDENCE = 0.6
LOW_FPS = 60.0


@dataclass(frozen=True)
class CoachingInput:
    findings: tuple[FaultFinding, ...]
    metrics: Mapping[str, MetricValue]
    outcome: ShotOutcome | None
    fps: float
    height_known: bool
    phase_confidence: float
    view_label: str
    view_detected: bool
    slowmo_factor: float = 1.0  # detected slow-down of an exported slo-mo


class RuleCoach:
    """Stateless apart from its (read-only) catalogues; safe to share."""

    def __init__(self, faults: tuple[FaultDefinition, ...], metrics: tuple[MetricDefinition, ...],
                 drills: DrillLibrary) -> None:
        self._faults = {f.key: f for f in faults}
        self._metrics = {m.key: m for m in metrics}
        self._drills = drills

    def rank(self, findings: tuple[FaultFinding, ...], outcome: ShotOutcome | None) -> list[FaultFinding]:
        """Findings in the order to work on them."""
        def weight(finding: FaultFinding) -> float:
            fault = self._faults[finding.key]
            boost = OUTCOME_BOOST if outcome is not None and outcome in fault.causes else 1.0
            return finding.score * finding.confidence * (1 + PRIORITY_WEIGHT * fault.priority) * boost
        return sorted(findings, key=weight, reverse=True)

    def report(self, data: CoachingInput) -> CoachingReport:
        ranked = self.rank(data.findings, data.outcome)
        confident = [f for f in ranked if f.is_confident]
        priority = confident[0] if confident else None
        return CoachingReport(
            source=ReportSource.RULES,
            headline=self._headline(priority, ranked),
            priority_fault=priority.key if priority else None,
            priority_reason=self._reason(priority, data.outcome) if priority else "",
            drills=self._drills_for(confident),
            strengths=self._strengths(data),
            caveats=self._caveats(data),
        )

    # --- pieces ------------------------------------------------------------

    def _headline(self, priority: FaultFinding | None, ranked: list[FaultFinding]) -> str:
        if priority is None and not ranked:
            return ("Nothing stands out against the typical ranges on this swing. Patterns across several "
                    "swings will say more than one clip.")
        if priority is None:
            return ("A few possible issues, but none measured confidently enough to call. Better footage "
                    "(tripod, whole body in frame, slow-mo) would settle it.")
        others = len(ranked) - 1
        tail = f" {others} other issue{'s' if others != 1 else ''} flagged below." if others else ""
        return f"Main thing to work on: {self._faults[priority.key].name.lower()}.{tail}"

    def _reason(self, finding: FaultFinding, outcome: ShotOutcome | None) -> str:
        fault = self._faults[finding.key]
        parts = [fault.why_it_matters]
        evidence = finding.evidence[0]
        metric = self._metrics.get(evidence.metric_key)
        if metric is not None:
            measured = f"{metric.label}: {format_value(evidence.value, metric.unit)}"
            if metric.typical is not None:
                measured += f" (typical {format_range(metric.typical.low, metric.typical.high, metric.unit)})"
            parts.append(measured + ".")
        if outcome is not None and outcome in fault.causes:
            parts.append(f"It's a common cause of the {outcome.value} you tagged on this swing.")
        return " ".join(parts)

    def _drills_for(self, confident: list[FaultFinding]) -> tuple[DrillPick, ...]:
        picks: list[DrillPick] = []
        chosen: set[str] = set()
        for rank, finding in enumerate(confident):
            fault = self._faults[finding.key]
            wanted = DRILLS_FOR_PRIORITY if rank == 0 else 1
            for drill_key in fault.drills:
                if len(picks) >= MAX_DRILLS or wanted == 0:
                    break
                if drill_key in chosen or drill_key not in self._drills:
                    continue
                picks.append(DrillPick(fault_key=fault.key, reason=f"For {fault.name.lower()}.", drill_key=drill_key))
                chosen.add(drill_key)
                wanted -= 1
        return tuple(picks)

    def _strengths(self, data: CoachingInput) -> tuple[str, ...]:
        flagged = {e.metric_key for f in data.findings for e in f.evidence}
        lines = []
        for key, value in data.metrics.items():
            metric = self._metrics.get(key)
            if (metric is None or metric.typical is None or key in flagged
                    or value.confidence < STRENGTH_MIN_CONFIDENCE or not metric.typical.contains(value.value)):
                continue
            lines.append((metric.group.value, f"{metric.label} is in the typical range "
                                               f"({format_value(value.value, metric.unit)})."))
        order = ["posture", "body", "head", "arms", "tempo"]
        lines.sort(key=lambda item: order.index(item[0]) if item[0] in order else len(order))
        return tuple(text for _, text in lines[:MAX_STRENGTHS])

    def _caveats(self, data: CoachingInput) -> tuple[str, ...]:
        caveats = []
        if data.fps < LOW_FPS:
            caveats.append(f"Filmed at {data.fps:.0f} fps, so tempo and phase timing are approximate. "
                           "Slow-mo (120–240 fps) would sharpen them.")
        if not data.height_known:
            caveats.append("Distances assume a height of 175 cm. Add your height to the profile for accurate "
                           "centimetres.")
        if data.phase_confidence < 0.5:
            caveats.append("Swing phases were hard to find on this clip. Check the timeline markers before "
                           "trusting the numbers.")
        if data.slowmo_factor > 1:
            caveats.append("This looks like a slow-motion clip exported at normal speed "
                           f"({data.slowmo_factor:g}× slower), "
                           f"so timing was measured at {data.fps:.0f} fps. If parts of the clip play at normal "
                           "speed, tempo can be off; export the original from Photos, or set the frame rate on "
                           "the session page.")
        if data.view_detected:
            caveats.append(f"The camera angle was detected as {data.view_label.lower()}. If that's wrong, "
                           "change it on the session page and re-analyze.")
        caveats.append("Thresholds are rules of thumb, not validated norms. Use them as prompts to look at "
                       "the video, not verdicts.")
        return tuple(caveats)


_UNIT_SUFFIX = {Unit.CM: " cm", Unit.DEGREES: "°", Unit.MILLISECONDS: " ms", Unit.RATIO: ":1"}


def format_value(value: float, unit: Unit) -> str:
    digits = {Unit.CM: 1, Unit.DEGREES: 0, Unit.MILLISECONDS: 0, Unit.RATIO: 1}[unit]
    sign = "+" if unit is Unit.CM and value > 0 else ""
    return f"{sign}{_round_half_up(value, digits)}{_UNIT_SUFFIX[unit]}"


def format_range(low: float, high: float, unit: Unit) -> str:
    digits = 1 if unit is Unit.RATIO else 0
    return f"{_round_half_up(low, digits)} to {_round_half_up(high, digits)}{_UNIT_SUFFIX[unit]}"


def _round_half_up(value: float, digits: int) -> str:
    # Matches the browser's toFixed so the UI and these sentences agree (24.5 -> 25, not 24).
    quantum = Decimal(1).scaleb(-digits)
    return str(Decimal(repr(value)).quantize(quantum, rounding=ROUND_HALF_UP))
