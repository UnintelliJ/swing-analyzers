"""JSON shapes at the HTTP boundary. Input models validate; output models serialize."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from swing.domain.body import Handedness
from swing.domain.body import Handedness as _Handedness
from swing.domain.coaching import CoachingReport, Drill, DrillPick
from swing.domain.diagnosis import FaultDefinition, FaultFinding
from swing.domain.metrics import MetricDefinition, MetricValue
from swing.domain.records import (
    CameraView,
    Profile,
    ProfileDraft,
    Recording,
    Session,
    ShotOutcome,
    Sport,
    Swing,
)
from swing.storage.repositories import SessionSummary

# --- inputs -------------------------------------------------------------------


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    handedness: Handedness
    height_cm: float | None = Field(default=None, ge=80, le=250)
    handicap: float | None = Field(default=None, ge=-10, le=54)
    typical_miss: str | None = Field(default=None, max_length=200)
    goals: str | None = Field(default=None, max_length=2000)

    def to_draft(self) -> ProfileDraft:
        return ProfileDraft(self.name, self.handedness, self.height_cm, self.handicap,
                            _blank_to_none(self.typical_miss), _blank_to_none(self.goals))


class SessionIn(BaseModel):
    sport: Sport = Sport.GOLF
    location: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)


class ReanalyzeIn(BaseModel):
    """Omit a field to keep it; "auto" re-detects it."""

    camera_view: Literal["auto", "face_on", "dtl"] | None = None
    real_fps: Literal["auto"] | Annotated[float, Field(ge=1, le=2000)] | None = None


class SwingNotesIn(BaseModel):
    shot_outcome: ShotOutcome | None = None
    feel_note: str | None = Field(default=None, max_length=2000)


# --- outputs ------------------------------------------------------------------


class ProfileOut(BaseModel):
    id: int
    name: str
    handedness: Handedness
    height_cm: float | None
    handicap: float | None
    typical_miss: str | None
    goals: str | None
    created_at: datetime

    @classmethod
    def of(cls, p: Profile) -> ProfileOut:
        d = p.draft
        return cls(id=p.id, name=d.name, handedness=d.handedness, height_cm=d.height_cm, handicap=d.handicap,
                   typical_miss=d.typical_miss, goals=d.goals, created_at=p.created_at)


class SessionOut(BaseModel):
    id: int
    profile_id: int
    sport: Sport
    started_at: datetime
    location: str | None
    notes: str | None

    @classmethod
    def of(cls, s: Session) -> SessionOut:
        return cls(id=s.id, profile_id=s.profile_id, sport=s.sport, started_at=s.started_at,
                   location=s.location, notes=s.notes)


class SessionSummaryOut(SessionOut):
    recording_count: int
    swing_count: int

    @classmethod
    def of_summary(cls, s: SessionSummary) -> SessionSummaryOut:
        return cls(**SessionOut.of(s.session).model_dump(), recording_count=s.recording_count,
                   swing_count=s.swing_count)


class SwingSummaryOut(BaseModel):
    id: int
    index: int
    start_frame: int
    end_frame: int
    phase_confidence: float
    shot_outcome: ShotOutcome | None
    feel_note: str | None

    @classmethod
    def of(cls, s: Swing) -> SwingSummaryOut:
        return cls(id=s.id, index=s.index, start_frame=s.start_frame, end_frame=s.end_frame,
                   phase_confidence=s.phase_confidence, shot_outcome=s.shot_outcome, feel_note=s.feel_note)


class RecordingOut(BaseModel):
    id: int
    session_id: int
    original_name: str
    status: str
    error: str | None
    progress: float | None
    camera_view: CameraView | None
    view_detected: bool
    club: str | None
    fps_override: float | None
    video_fps: float | None
    slowmo_factor: float
    effective_fps: float | None  # real-time fps used for all timing
    frame_count: int | None
    width: int | None
    height: int | None
    created_at: datetime
    swings: list[SwingSummaryOut]

    @classmethod
    def of(cls, r: Recording, swings: tuple[Swing, ...], progress: float | None) -> RecordingOut:
        v = r.video
        return cls(
            id=r.id, session_id=r.session_id, original_name=r.original_name, status=r.status.value,
            error=r.error, progress=progress, camera_view=r.capture.camera_view, view_detected=r.view_detected,
            club=r.capture.club, fps_override=r.capture.fps_override,
            video_fps=v.fps if v else None, slowmo_factor=r.slowmo_factor, effective_fps=r.effective_fps,
            frame_count=v.frame_count if v else None,
            width=v.width if v else None, height=v.height if v else None,
            created_at=r.created_at, swings=[SwingSummaryOut.of(s) for s in swings],
        )


class SessionDetailOut(BaseModel):
    session: SessionOut
    profile: ProfileOut
    recordings: list[RecordingOut]


class RangeOut(BaseModel):
    low: float
    high: float


class MetricDefinitionOut(BaseModel):
    key: str
    label: str
    unit: str
    group: str
    views: list[CameraView]
    description: str
    sign_note: str
    typical: RangeOut | None
    phases: list[str]

    @classmethod
    def of(cls, d: MetricDefinition) -> MetricDefinitionOut:
        return cls(key=d.key, label=d.label, unit=d.unit.value, group=d.group.value,
                   views=sorted(d.views, key=lambda v: v.value), description=d.description,
                   sign_note=d.sign_note,
                   typical=RangeOut(low=d.typical.low, high=d.typical.high) if d.typical else None,
                   phases=list(d.phases))


class MetricOut(MetricDefinitionOut):
    value: float
    confidence: float
    status: Literal["within", "below", "above", "no_range"]

    @classmethod
    def of_value(cls, d: MetricDefinition, v: MetricValue) -> MetricOut:
        if d.typical is None:
            status = "no_range"
        elif v.value < d.typical.low:
            status = "below"
        elif v.value > d.typical.high:
            status = "above"
        else:
            status = "within"
        return cls(**MetricDefinitionOut.of(d).model_dump(), value=v.value, confidence=v.confidence, status=status)


class PhaseOut(BaseModel):
    key: str
    label: str
    description: str
    frame: int


class DrillOut(BaseModel):
    key: str
    name: str
    summary: str
    steps: list[str]
    feel: str
    success: str
    equipment: list[str]
    reps: str
    setting: str
    faults: list[str]  # derived: faults that list this drill

    @classmethod
    def of(cls, d: Drill, faults: list[str]) -> DrillOut:
        return cls(key=d.key, name=d.name, summary=d.summary, steps=list(d.steps), feel=d.feel,
                   success=d.success, equipment=list(d.equipment), reps=d.reps, setting=d.setting.value,
                   faults=faults)


class FaultDefinitionOut(BaseModel):
    key: str
    name: str
    summary: str
    why_it_matters: str
    phase: str
    views: list[CameraView]
    focus: list[str]
    guides: list[str]
    drills: list[str]
    causes: list[ShotOutcome]

    @classmethod
    def of(cls, f: FaultDefinition) -> FaultDefinitionOut:
        return cls(key=f.key, name=f.name, summary=f.summary, why_it_matters=f.why_it_matters, phase=f.phase,
                   views=sorted(f.views, key=lambda v: v.value), focus=[r.value for r in f.focus],
                   guides=[g.value for g in f.guides], drills=list(f.drills), causes=list(f.causes))


class EvidenceOut(BaseModel):
    metric_key: str
    label: str
    unit: str
    value: float
    onset: float
    direction: Literal["above", "below"]


class FaultOut(FaultDefinitionOut):
    severity: Literal["mild", "moderate", "severe"]
    score: float
    confidence: float
    confident: bool
    phase_frame: int | None
    joints: list[int]  # joint indexes to highlight, resolved for the golfer's handedness
    evidence: list[EvidenceOut]
    matches_outcome: bool

    @classmethod
    def of_finding(cls, f: FaultDefinition, finding: FaultFinding, metrics: dict[str, MetricDefinition],
                   phase_frame: int | None, joints: list[int], outcome: ShotOutcome | None) -> FaultOut:
        evidence = [
            EvidenceOut(metric_key=e.metric_key, label=metrics[e.metric_key].label,
                        unit=metrics[e.metric_key].unit.value, value=e.value, onset=e.onset,
                        direction=e.direction.value)
            for e in finding.evidence if e.metric_key in metrics
        ]
        return cls(**FaultDefinitionOut.of(f).model_dump(), severity=finding.severity.value,
                   score=round(finding.score, 3), confidence=round(finding.confidence, 3),
                   confident=finding.is_confident, phase_frame=phase_frame, joints=joints,
                   evidence=evidence, matches_outcome=outcome is not None and outcome in f.causes)


class DrillPickOut(BaseModel):
    drill: DrillOut
    fault_key: str | None
    reason: str
    reps: str | None
    custom: bool


class PointOut(BaseModel):
    x: float
    y: float


class ObservationOut(BaseModel):
    phase: str
    phase_frame: int | None
    finding: str
    regions: list[str]
    joints: list[int]  # resolved for the golfer's handedness, for highlighting
    point: PointOut | None
    severity: str
    confidence: str


class RuleVerdictOut(BaseModel):
    fault_key: str
    fault_name: str
    verdict: str
    note: str


class CoachingOut(BaseModel):
    """One shape for every coach. Claude-only fields are empty for rule reports."""

    source: str
    headline: str
    priority_fault: str | None
    priority_name: str | None
    priority_phase: str | None
    priority_reason: str
    root_cause: str | None
    drills: list[DrillPickOut]
    observations: list[ObservationOut]
    rule_verdicts: list[RuleVerdictOut]
    practice_plan: list[str]
    film_next: list[str]
    strengths: list[str]
    caveats: list[str]

    @classmethod
    def of(cls, r: CoachingReport, drill_out: dict[str, DrillOut], phases: dict[str, int],
           handedness: _Handedness, fault_names: dict[str, str]) -> CoachingOut:
        def pick(p: DrillPick) -> DrillPickOut | None:
            if p.custom is not None:
                drill = DrillOut.of(p.custom, [p.fault_key] if p.fault_key else [])
            elif p.drill_key in drill_out:
                drill = drill_out[p.drill_key]  # type: ignore[index]
            else:
                return None
            return DrillPickOut(drill=drill, fault_key=p.fault_key, reason=p.reason, reps=p.reps,
                                custom=p.custom is not None)

        observations = [
            ObservationOut(
                phase=o.phase, phase_frame=phases.get(o.phase), finding=o.finding,
                regions=[r.value for r in o.regions],
                joints=sorted({j.value for r in o.regions for j in r.joints(handedness)}),
                point=PointOut(x=o.point[0], y=o.point[1]) if o.point else None,
                severity=o.severity.value, confidence=o.confidence.value,
            )
            for o in r.observations
        ]
        return cls(
            source=r.source.value, headline=r.headline, priority_fault=r.priority_fault,
            priority_name=r.priority_name or fault_names.get(r.priority_fault or ""),
            priority_phase=r.priority_phase, priority_reason=r.priority_reason, root_cause=r.root_cause,
            drills=[d for d in (pick(p) for p in r.drills) if d is not None],
            observations=observations,
            rule_verdicts=[RuleVerdictOut(fault_key=v.fault_key, fault_name=fault_names.get(v.fault_key, v.fault_key),
                                          verdict=v.verdict.value, note=v.note) for v in r.rule_verdicts],
            practice_plan=list(r.practice_plan), film_next=list(r.film_next),
            strengths=list(r.strengths), caveats=list(r.caveats),
        )


class ReportOut(BaseModel):
    id: int
    swing_id: int
    source: str
    status: Literal["running", "done", "failed"]
    error: str | None
    model: str | None
    created_at: datetime
    finished_at: datetime | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    coaching: CoachingOut | None


class ClaudeStatusOut(BaseModel):
    available: bool
    model: str
    estimate: str
    setup_hint: str


class ExportOut(BaseModel):
    directory: str
    command: str
    analysis_file: str


class TapeIn(BaseModel):
    report_id: int | None = None  # None = the rule-based report


class TapeOut(BaseModel):
    filename: str
    url: str
    duration_s: float
    size_bytes: int


class SwingDetailOut(BaseModel):
    swing: SwingSummaryOut
    recording: RecordingOut
    session: SessionOut
    profile: ProfileOut
    phases: list[PhaseOut]
    metrics: list[MetricOut]
    siblings: list[int]
    faults: list[FaultOut]
    coaching: CoachingOut


class PoseOut(BaseModel):
    """Overlay data. `frames[i]` is video frame `start + i`; each joint is [x, y, visibility]
    in video pixels, or null where the joint wasn't found."""

    video_fps: float
    width: int
    height: int
    start: int
    frames: list[list[list[float] | None]]


class CatalogOut(BaseModel):
    sport: Sport
    phases: list[dict[str, str]]
    metrics: list[MetricDefinitionOut]
    joints: list[str]
    skeleton: list[tuple[int, int]]
    shot_outcomes: list[ShotOutcome]
    camera_views: list[dict[str, str]]
    faults: list[FaultDefinitionOut]
    drills: list[DrillOut]


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None
