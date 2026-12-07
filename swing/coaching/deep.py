"""The contract for Claude's deep analysis: schema, validation, conversion.

The same JSON shape comes from two places, the in-app API call
(structured output) and Claude Code writing analysis.json, so both are
checked by one validator and turned into the same CoachingReport.

The schema avoids nulls on purpose: an empty string means "none" and
`has_point` says whether x/y are meaningful. That keeps it inside the
subset that strict structured outputs accept.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from swing.domain.coaching import (
    CoachingReport,
    Confidence,
    Drill,
    DrillPick,
    DrillSetting,
    Observation,
    ObservationSeverity,
    ReportSource,
    RuleVerdict,
    Verdict,
)
from swing.domain.diagnosis import BodyRegion
from swing.sports.base import SportModule

MAX_OBSERVATIONS = 8
MAX_DRILLS = 4
MAX_LIST = 6


class AnalysisFormatError(ValueError):
    """The analysis JSON doesn't match the contract. The message says what to fix."""


@dataclass(frozen=True)
class Catalogue:
    """What a valid analysis may refer to, for one sport."""

    fault_keys: tuple[str, ...]
    drill_keys: tuple[str, ...]
    phase_keys: tuple[str, ...]

    @classmethod
    def of(cls, module: SportModule) -> Catalogue:
        return cls(
            fault_keys=tuple(f.key for f in module.fault_definitions()),
            drill_keys=tuple(d.key for d in module.drill_library().all()),
            phase_keys=tuple(p.key for p in module.phases()),
        )


# --- schema (what Claude is asked to produce) -----------------------------------


def analysis_schema(catalogue: Catalogue) -> dict[str, Any]:
    """Strict JSON schema for the analysis. Enums pin keys to the real catalogue."""
    def obj(properties: dict[str, Any]) -> dict[str, Any]:
        return {"type": "object", "properties": properties, "required": list(properties),
                "additionalProperties": False}

    text = {"type": "string"}
    texts = {"type": "array", "items": text}
    phase = {"type": "string", "enum": list(catalogue.phase_keys)}
    fault_or_none = {"type": "string", "enum": ["", *catalogue.fault_keys]}
    return obj({
        "headline": text,
        "priority": obj({
            "fault_key": fault_or_none,
            "name": text,
            "phase": phase,
            "root_cause": text,
            "why_it_matters": text,
            "evidence": text,
        }),
        "observations": {"type": "array", "items": obj({
            "phase": phase,
            "finding": text,
            "regions": {"type": "array", "items": {"type": "string", "enum": [r.value for r in BodyRegion]}},
            "has_point": {"type": "boolean"},
            "x": {"type": "number"},
            "y": {"type": "number"},
            "severity": {"type": "string", "enum": [s.value for s in ObservationSeverity]},
            "confidence": {"type": "string", "enum": [c.value for c in Confidence]},
        })},
        "rule_verdicts": {"type": "array", "items": obj({
            "fault_key": {"type": "string", "enum": list(catalogue.fault_keys)},
            "verdict": {"type": "string", "enum": [v.value for v in Verdict]},
            "note": text,
        })},
        "drills": {"type": "array", "items": obj({
            "drill_key": {"type": "string", "enum": ["", *catalogue.drill_keys]},
            "name": text,
            "for_fault": fault_or_none,
            "reason": text,
            "reps": text,
            "steps": texts,
            "feel": text,
        })},
        "practice_plan": texts,
        "strengths": texts,
        "film_next": texts,
        "caveats": texts,
    })


# --- validation (what we accept) --------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Priority(_Strict):
    fault_key: str
    name: str = Field(min_length=1, max_length=120)
    phase: str
    root_cause: str = Field(min_length=1)
    why_it_matters: str = Field(min_length=1)
    evidence: str


class _Observation(_Strict):
    phase: str
    finding: str = Field(min_length=1)
    regions: list[BodyRegion]
    has_point: bool
    x: float
    y: float
    severity: ObservationSeverity
    confidence: Confidence


class _Verdict(_Strict):
    fault_key: str
    verdict: Verdict
    note: str


class _Drill(_Strict):
    drill_key: str
    name: str = Field(min_length=1, max_length=120)
    for_fault: str
    reason: str = Field(min_length=1)
    reps: str
    steps: list[str]
    feel: str


class _Analysis(_Strict):
    headline: str = Field(min_length=1, max_length=300)
    priority: _Priority
    observations: list[_Observation] = Field(max_length=MAX_OBSERVATIONS)
    rule_verdicts: list[_Verdict]
    drills: list[_Drill] = Field(min_length=1, max_length=MAX_DRILLS)
    practice_plan: list[str] = Field(max_length=MAX_LIST)
    strengths: list[str] = Field(max_length=MAX_LIST)
    film_next: list[str] = Field(max_length=MAX_LIST)
    caveats: list[str] = Field(max_length=MAX_LIST)


def to_report(payload: Any, catalogue: Catalogue, source: ReportSource) -> CoachingReport:
    """Validate an analysis payload and convert it.

    Raises:
        AnalysisFormatError: with every problem listed, so the author (Claude
            Code, or a retry) can fix the JSON.
    """
    try:
        a = _Analysis.model_validate(payload)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise AnalysisFormatError(problems) from exc

    problems: list[str] = []

    def check(value: str, allowed: tuple[str, ...], where: str, blank_ok: bool = False) -> str | None:
        if blank_ok and value == "":
            return None
        if value not in allowed:
            problems.append(f"{where}: {value!r} is not one of {', '.join(allowed)}")
        return value

    priority_fault = check(a.priority.fault_key, catalogue.fault_keys, "priority.fault_key", blank_ok=True)
    check(a.priority.phase, catalogue.phase_keys, "priority.phase")

    observations = []
    for i, o in enumerate(a.observations):
        check(o.phase, catalogue.phase_keys, f"observations.{i}.phase")
        if o.has_point and not (0 <= o.x <= 1 and 0 <= o.y <= 1):
            problems.append(f"observations.{i}: x and y must be between 0 and 1")
            continue
        observations.append(Observation(o.phase, o.finding, tuple(o.regions),
                                        (o.x, o.y) if o.has_point else None, o.severity, o.confidence))

    verdicts = []
    for i, v in enumerate(a.rule_verdicts):
        check(v.fault_key, catalogue.fault_keys, f"rule_verdicts.{i}.fault_key")
        verdicts.append(RuleVerdict(v.fault_key, v.verdict, v.note))

    drills = []
    for i, d in enumerate(a.drills):
        fault = check(d.for_fault, catalogue.fault_keys, f"drills.{i}.for_fault", blank_ok=True)
        reps = d.reps or None
        if d.drill_key:
            check(d.drill_key, catalogue.drill_keys, f"drills.{i}.drill_key")
            drills.append(DrillPick(fault_key=fault, reason=d.reason, drill_key=d.drill_key, reps=reps))
        elif not d.steps:
            problems.append(f"drills.{i}: a custom drill (empty drill_key) needs steps")
        else:
            custom = Drill(key=f"custom_{_slug(d.name)}", name=d.name, summary=d.reason, steps=tuple(d.steps),
                           feel=d.feel, success="", equipment=(), reps=d.reps or "As needed",
                           setting=DrillSetting.ANYWHERE)
            drills.append(DrillPick(fault_key=fault, reason=d.reason, custom=custom, reps=reps))

    if problems:
        raise AnalysisFormatError("; ".join(problems))

    reason = " ".join(part for part in (a.priority.why_it_matters, a.priority.evidence) if part)
    return CoachingReport(
        source=source,
        headline=a.headline,
        priority_fault=priority_fault,
        priority_reason=reason,
        drills=tuple(drills),
        strengths=tuple(a.strengths),
        caveats=tuple(a.caveats),
        priority_name=a.priority.name,
        priority_phase=a.priority.phase,
        root_cause=a.priority.root_cause,
        observations=tuple(observations),
        rule_verdicts=tuple(verdicts),
        practice_plan=tuple(a.practice_plan),
        film_next=tuple(a.film_next),
    )


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "drill"

