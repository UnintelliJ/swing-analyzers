"""HTTP routes for progress over time: trends, swing lists, drills, Claude reviews."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from swing.analysis.progress import DrillEffect, Progress, default_view, progress
from swing.api.coaching_routes import drills_out
from swing.api.schemas import DrillOut, ExportOut, RangeOut
from swing.app_services import Services
from swing.coaching.drill_service import AssignedDrill
from swing.coaching.progress_review import REVIEW_FILE, SPORT, ReviewView
from swing.domain.records import CameraView
from swing.sports.registry import module_for

HISTORY = 300

# --- shapes -----------------------------------------------------------------------------


class SessionOut(BaseModel):
    id: int
    started_at: datetime
    location: str | None
    swings: int


class PointOut(BaseModel):
    swing_id: int
    session_id: int
    value: float
    confidence: float
    club: str | None
    outcome: str | None


class SessionMedianOut(BaseModel):
    session_id: int
    median: float
    swings: int


class ChangeOut(BaseModel):
    baseline: float
    recent: float
    delta: float
    spread: float
    verdict: Literal["better", "worse", "steady"]
    baseline_swings: int
    recent_swings: int


class TrendOut(BaseModel):
    key: str
    label: str
    unit: str
    group: str
    description: str
    sign_note: str
    typical: RangeOut | None
    points: list[PointOut]
    sessions: list[SessionMedianOut]
    change: ChangeOut | None


class FaultRateOut(BaseModel):
    key: str
    name: str
    by_session: list[dict[str, int]]  # {session_id, with_fault, swings}
    overall: float


class ProgressOut(BaseModel):
    view: CameraView
    views: list[dict[str, Any]]  # {view, label, swings}
    sessions: list[SessionOut]
    metrics: list[TrendOut]
    faults: list[FaultRateOut]
    outcomes: list[dict[str, Any]]  # {outcome, count}


class SwingListItem(BaseModel):
    id: int
    session_id: int
    started_at: datetime
    index: int
    club: str | None
    camera_view: CameraView | None
    outcome: str | None
    top_fault: str | None
    tempo_ratio: float | None


class EffectOut(BaseModel):
    metric_key: str
    label: str
    unit: str
    typical: RangeOut | None
    before: float | None
    after: float | None
    before_swings: int
    after_swings: int
    verdict: Literal["better", "worse", "steady"] | None


class AssignedDrillOut(BaseModel):
    id: int
    status: Literal["active", "done", "dropped"]
    assigned_at: datetime
    closed_at: datetime | None
    fault_key: str | None
    fault_name: str | None
    report_id: int | None
    practice_count: int
    last_practiced: datetime | None
    custom: bool
    drill: DrillOut
    effects: list[EffectOut]


class AssignIn(BaseModel):
    drill_key: str = Field(min_length=1)
    fault_key: str | None = None


class StatusIn(BaseModel):
    status: Literal["active", "done", "dropped"]


class PracticeIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ReviewOut(BaseModel):
    id: int
    source: str
    status: Literal["running", "done", "failed"]
    error: str | None
    model: str | None
    created_at: datetime
    cost_usd: float | None
    review: dict[str, Any] | None
    drill_names: dict[str, str]
    fault_names: dict[str, str]


# --- routes ------------------------------------------------------------------------------


def progress_routes(services: Services) -> APIRouter:
    api = APIRouter(prefix="/api")
    library, drill_service, reviews = services.library, services.drills, services.reviews
    module = module_for(SPORT)
    metric_defs = {m.key: m for m in module.metric_definitions()}
    fault_names = {f.key: f.name for f in module.fault_definitions()}

    def history(profile_id: int):
        library.get_profile(profile_id)  # NotFound
        return [d for d in library.history(profile_id, limit=HISTORY) if d.session.sport is SPORT]

    @api.get("/profiles/{profile_id}/progress")
    def get_progress(profile_id: int, view: CameraView | None = None) -> ProgressOut:
        details = history(profile_id)
        return _progress_out(progress(details, module, view or default_view(details)))

    @api.get("/profiles/{profile_id}/swings")
    def list_swings(profile_id: int, view: CameraView | None = None) -> list[SwingListItem]:
        items = []
        for d in history(profile_id):
            if view is not None and d.recording.capture.camera_view is not view:
                continue
            tempo = next((m.value for m in d.metrics if m.key == "tempo_ratio"), None)
            items.append(SwingListItem(
                id=d.swing.id, session_id=d.session.id, started_at=d.session.started_at, index=d.swing.index,
                club=d.recording.capture.club, camera_view=d.recording.capture.camera_view,
                outcome=d.swing.shot_outcome.value if d.swing.shot_outcome else None,
                top_fault=next((f.key for f in d.findings if f.is_confident), None), tempo_ratio=tempo,
            ))
        return items

    # drills

    @api.get("/profiles/{profile_id}/drills")
    def list_drills(profile_id: int) -> list[AssignedDrillOut]:
        return [_assigned_out(a) for a in drill_service.list(profile_id)]

    @api.post("/profiles/{profile_id}/drills", status_code=status.HTTP_201_CREATED)
    def assign(profile_id: int, body: AssignIn) -> AssignedDrillOut:
        created = drill_service.assign_library(profile_id, body.drill_key, body.fault_key)
        return _find(profile_id, created.id)

    @api.post("/reports/{report_id}/drills/{index}", status_code=status.HTTP_201_CREATED)
    def assign_from_report(report_id: int, index: int) -> AssignedDrillOut:
        created = drill_service.assign_from_report(report_id, index)
        return _find(created.profile_id, created.id)

    @api.patch("/drill-assignments/{assignment_id}")
    def set_status(assignment_id: int, body: StatusIn) -> AssignedDrillOut:
        updated = drill_service.set_status(assignment_id, body.status)
        return _find(updated.profile_id, updated.id)

    @api.post("/drill-assignments/{assignment_id}/practice")
    def practice(assignment_id: int, body: PracticeIn) -> AssignedDrillOut:
        updated = drill_service.log_practice(assignment_id, (body.note or "").strip() or None)
        return _find(updated.profile_id, updated.id)

    @api.delete("/drill-assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_assignment(assignment_id: int) -> Response:
        drill_service.delete(assignment_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # Claude progress reviews

    @api.get("/profiles/{profile_id}/reviews")
    def list_reviews(profile_id: int) -> list[ReviewOut]:
        return [_review_out(v) for v in reviews.reviews(profile_id)]

    @api.post("/profiles/{profile_id}/reviews/claude", status_code=status.HTTP_202_ACCEPTED)
    def start_review(profile_id: int) -> ReviewOut:
        started = reviews.start(profile_id)
        return next(_review_out(v) for v in reviews.reviews(profile_id) if v.stored.id == started.id)

    @api.post("/profiles/{profile_id}/reviews/export")
    def export_review(profile_id: int) -> ExportOut:
        directory = reviews.export(profile_id)
        return ExportOut(directory=str(directory), command="/review-progress",
                         analysis_file=str(directory / REVIEW_FILE))

    @api.post("/profiles/{profile_id}/reviews/import", status_code=status.HTTP_201_CREATED)
    def import_review(profile_id: int) -> ReviewOut:
        try:
            stored = reviews.import_review(profile_id)
        except FileNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        return next(_review_out(v) for v in reviews.reviews(profile_id) if v.stored.id == stored.id)

    @api.delete("/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_review(review_id: int) -> Response:
        reviews.delete(review_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # --- mapping -------------------------------------------------------------------------

    def _range(key: str) -> RangeOut | None:
        typical = metric_defs[key].typical
        return RangeOut(low=typical.low, high=typical.high) if typical else None

    def _progress_out(p: Progress) -> ProgressOut:
        return ProgressOut(
            view=p.view,
            views=[{"view": v.value, "label": v.label, "swings": n} for v, n in p.views],
            sessions=[SessionOut(id=s.id, started_at=s.started_at, location=s.location, swings=s.swings)
                      for s in p.sessions],
            metrics=[TrendOut(
                key=m.key, label=metric_defs[m.key].label, unit=metric_defs[m.key].unit.value,
                group=metric_defs[m.key].group.value, description=metric_defs[m.key].description,
                sign_note=metric_defs[m.key].sign_note, typical=_range(m.key),
                points=[PointOut(**vars(pt)) for pt in m.points],
                sessions=[SessionMedianOut(**vars(s)) for s in m.sessions],
                change=ChangeOut(baseline=m.change.baseline, recent=m.change.recent, delta=m.change.delta,
                                 spread=m.change.spread, verdict=m.change.verdict.value,
                                 baseline_swings=m.change.baseline_swings,
                                 recent_swings=m.change.recent_swings) if m.change else None,
            ) for m in p.metrics],
            faults=[FaultRateOut(key=f.key, name=fault_names.get(f.key, f.key), overall=round(f.overall, 3),
                                 by_session=[{"session_id": s, "with_fault": h, "swings": n}
                                             for s, h, n in f.by_session])
                    for f in p.faults],
            outcomes=[{"outcome": o, "count": n} for o, n in p.outcomes],
        )

    def _effect(e: DrillEffect) -> EffectOut:
        d = metric_defs[e.metric_key]
        return EffectOut(metric_key=e.metric_key, label=d.label, unit=d.unit.value, typical=_range(e.metric_key),
                         before=e.before, after=e.after, before_swings=e.before_swings,
                         after_swings=e.after_swings, verdict=e.verdict.value if e.verdict else None)

    def _assigned_out(a: AssignedDrill) -> AssignedDrillOut:
        library_drills = drills_out(module)
        x = a.assignment
        drill = library_drills.get(x.drill_key or "") or DrillOut.of(a.drill, [x.fault_key] if x.fault_key else [])
        return AssignedDrillOut(
            id=x.id, status=x.status, assigned_at=x.assigned_at, closed_at=x.closed_at, fault_key=x.fault_key,
            fault_name=fault_names.get(x.fault_key or ""), report_id=x.report_id, practice_count=x.practice_count,
            last_practiced=x.last_practiced, custom=x.custom is not None, drill=drill,
            effects=[_effect(e) for e in a.effects],
        )

    def _find(profile_id: int, assignment_id: int) -> AssignedDrillOut:
        return next(_assigned_out(a) for a in drill_service.list(profile_id) if a.assignment.id == assignment_id)

    def _review_out(v: ReviewView) -> ReviewOut:
        s = v.stored
        return ReviewOut(
            id=s.id, source=s.source.value, status="failed" if v.problem and s.status == "done" else s.status,  # type: ignore[arg-type]
            error=v.problem or s.error, model=s.model, created_at=s.created_at,
            cost_usd=s.usage.cost_usd if s.usage else None,
            review=v.review.model_dump() if v.review else None,
            drill_names={d.key: d.name for d in module.drill_library().all()}, fault_names=fault_names,
        )

    return api
