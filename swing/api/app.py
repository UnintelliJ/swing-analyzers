"""FastAPI app: HTTP <-> SwingLibrary. No domain logic or SQL here."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated

import numpy as np
from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from swing.api.coaching_routes import coaching_routes, drills_out
from swing.api.progress_routes import progress_routes
from swing.api.schemas import (
    CatalogOut,
    CoachingOut,
    FaultDefinitionOut,
    FaultOut,
    MetricDefinitionOut,
    MetricOut,
    PhaseOut,
    PoseOut,
    ProfileIn,
    ProfileOut,
    ReanalyzeIn,
    RecordingOut,
    SessionDetailOut,
    SessionIn,
    SessionOut,
    SessionSummaryOut,
    SwingDetailOut,
    SwingNotesIn,
    SwingSummaryOut,
)
from swing.app_services import build_services
from swing.coaching.claude_api import ClaudeTransport, ClaudeUnavailable
from swing.coaching.deep import AnalysisFormatError
from swing.config import Settings
from swing.domain.body import SKELETON_EDGES, Joint
from swing.domain.records import CameraView, CaptureSettings, ShotOutcome, Sport
from swing.pose.estimator import PoseEstimator
from swing.services import KEEP_VIEW, NotFound, NotReady, SwingLibrary
from swing.sports.registry import module_for
from swing.storage.media import UploadRejected
from swing.storage.repositories import ConflictError, RecordingRepository

log = logging.getLogger(__name__)

EstimatorFactory = Callable[[], PoseEstimator]


def create_app(settings: Settings, estimator_factory: EstimatorFactory,
               claude_transport: Callable[[], ClaudeTransport] | None = None,
               has_credentials: Callable[[], bool] | None = None) -> FastAPI:
    """Build the app. The pose estimator and Claude transport are injected so tests can fake them."""
    overrides: dict = {}
    if claude_transport is not None:
        overrides["claude_transport"] = claude_transport
    if has_credentials is not None:
        overrides["has_credentials"] = has_credentials
    services = build_services(settings, estimator_factory, **overrides)
    db, worker, library = services.db, services.worker, services.library

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db.migrate()
        with db.transaction(write=True) as connection:
            backlog = RecordingRepository(connection).recover_interrupted()
        services.deep.recover()
        services.reviews.recover()
        worker.start(backlog)
        yield
        worker.stop()
        services.claude_pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Swing Analyzers", lifespan=lifespan)
    app.state.services = services
    app.state.library = library
    app.state.worker = worker
    _install_error_handlers(app)
    app.include_router(_routes(library))
    app.include_router(coaching_routes(services))
    app.include_router(progress_routes(services))
    if settings.web_dist.is_dir():
        _serve_frontend(app, settings)
    return app


def _install_error_handlers(app: FastAPI) -> None:
    def handler(code: int) -> Callable:
        async def respond(_: Request, exc: Exception) -> JSONResponse:
            return JSONResponse(status_code=code, content={"detail": str(exc)})
        return respond

    app.add_exception_handler(NotFound, handler(status.HTTP_404_NOT_FOUND))
    app.add_exception_handler(NotReady, handler(status.HTTP_409_CONFLICT))
    app.add_exception_handler(ConflictError, handler(status.HTTP_409_CONFLICT))
    app.add_exception_handler(UploadRejected, handler(status.HTTP_422_UNPROCESSABLE_CONTENT))
    app.add_exception_handler(NotImplementedError, handler(status.HTTP_422_UNPROCESSABLE_CONTENT))
    app.add_exception_handler(ClaudeUnavailable, handler(status.HTTP_503_SERVICE_UNAVAILABLE))
    app.add_exception_handler(AnalysisFormatError, handler(status.HTTP_422_UNPROCESSABLE_CONTENT))


def _routes(library: SwingLibrary) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/catalog/{sport}")
    def catalog(sport: Sport) -> CatalogOut:
        module = module_for(sport)
        return CatalogOut(
            sport=sport,
            phases=[{"key": p.key, "label": p.label, "description": p.description} for p in module.phases()],
            metrics=[MetricDefinitionOut.of(d) for d in module.metric_definitions()],
            joints=[j.name.lower() for j in Joint],
            skeleton=[(a.value, b.value) for a, b in SKELETON_EDGES],
            shot_outcomes=list(ShotOutcome),
            camera_views=[{"key": v.value, "label": v.label} for v in CameraView],
            faults=[FaultDefinitionOut.of(f) for f in module.fault_definitions()],
            drills=list(drills_out(module).values()),
        )

    # profiles

    @api.get("/profiles")
    def list_profiles() -> list[ProfileOut]:
        return [ProfileOut.of(p) for p in library.list_profiles()]

    @api.post("/profiles", status_code=status.HTTP_201_CREATED)
    def create_profile(body: ProfileIn) -> ProfileOut:
        return ProfileOut.of(library.create_profile(_draft(body)))

    @api.get("/profiles/{profile_id}")
    def get_profile(profile_id: int) -> ProfileOut:
        return ProfileOut.of(library.get_profile(profile_id))

    @api.put("/profiles/{profile_id}")
    def update_profile(profile_id: int, body: ProfileIn) -> ProfileOut:
        return ProfileOut.of(library.update_profile(profile_id, _draft(body)))

    @api.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_profile(profile_id: int) -> Response:
        library.delete_profile(profile_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # sessions

    @api.get("/profiles/{profile_id}/sessions")
    def list_sessions(profile_id: int) -> list[SessionSummaryOut]:
        return [SessionSummaryOut.of_summary(s) for s in library.list_sessions(profile_id)]

    @api.post("/profiles/{profile_id}/sessions", status_code=status.HTTP_201_CREATED)
    def create_session(profile_id: int, body: SessionIn) -> SessionOut:
        location = (body.location or "").strip() or None
        notes = (body.notes or "").strip() or None
        return SessionOut.of(library.create_session(profile_id, body.sport, location, notes))

    @api.get("/sessions/{session_id}")
    def session_detail(session_id: int) -> SessionDetailOut:
        detail = library.session_detail(session_id)
        return SessionDetailOut(
            session=SessionOut.of(detail.session),
            profile=ProfileOut.of(detail.profile),
            recordings=[RecordingOut.of(r.recording, r.swings, r.progress) for r in detail.recordings],
        )

    @api.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_session(session_id: int) -> Response:
        library.delete_session(session_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # recordings

    @api.post("/sessions/{session_id}/recordings", status_code=status.HTTP_202_ACCEPTED)
    def upload_recording(
        session_id: int,
        file: Annotated[UploadFile, File()],
        camera_view: Annotated[str, Form()] = "auto",
        club: Annotated[str | None, Form(max_length=40)] = None,
        fps_override: Annotated[float | None, Form(ge=1, le=2000)] = None,
    ) -> RecordingOut:
        view = None if camera_view == "auto" else _parse_view(camera_view)
        capture = CaptureSettings(view, (club or "").strip() or None, fps_override)
        recording = library.add_recording(session_id, capture, file.filename or "upload", file.file)
        return RecordingOut.of(recording, (), None)

    @api.get("/recordings/{recording_id}")
    def recording_detail(recording_id: int) -> RecordingOut:
        d = library.recording_detail(recording_id)
        return RecordingOut.of(d.recording, d.swings, d.progress)

    @api.post("/recordings/{recording_id}/reanalyze", status_code=status.HTTP_202_ACCEPTED)
    def reanalyze(recording_id: int, body: ReanalyzeIn | None = None) -> RecordingOut:
        view_choice = body.camera_view if body else None
        fps_choice = body.real_fps if body else None
        view = KEEP_VIEW if view_choice is None else (None if view_choice == "auto" else CameraView(view_choice))
        real_fps = KEEP_VIEW if fps_choice is None else (None if fps_choice == "auto" else float(fps_choice))
        library.reanalyze(recording_id, view, real_fps)
        return recording_detail(recording_id)

    @api.delete("/recordings/{recording_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_recording(recording_id: int) -> Response:
        library.delete_recording(recording_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @api.get("/recordings/{recording_id}/video")
    def video(recording_id: int) -> FileResponse:
        return FileResponse(library.video_file(recording_id), media_type="video/mp4")

    @api.get("/recordings/{recording_id}/pose")
    def pose(recording_id: int, start: int = 0, end: int | None = None) -> PoseOut:
        recording, track = library.pose(recording_id)
        stop = track.frame_count if end is None else min(end, track.frame_count)
        start = max(0, min(start, stop))
        xy = np.round(track.positions[start:stop], 1)
        vis = np.round(track.visibilities[start:stop], 2)
        frames: list[list[list[float] | None]] = []
        for f in range(stop - start):
            frames.append([
                None if np.isnan(xy[f, j, 0]) else [float(xy[f, j, 0]), float(xy[f, j, 1]), float(vis[f, j])]
                for j in range(xy.shape[1])
            ])
        assert recording.video is not None
        return PoseOut(video_fps=recording.video.fps, width=track.frame_size.width,
                       height=track.frame_size.height, start=start, frames=frames)

    # swings

    @api.get("/swings/{swing_id}")
    def swing_detail(swing_id: int) -> SwingDetailOut:
        d = library.swing_detail(swing_id)
        module = module_for(d.session.sport)
        definitions = {m.key: m for m in module.metric_definitions()}
        info = {p.key: p for p in module.phases()}
        order = list(info)
        phases = sorted(d.phases.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99)
        group_order = [m.group for m in module.metric_definitions()]
        metrics = sorted(
            (MetricOut.of_value(definitions[v.key], v) for v in d.metrics if v.key in definitions),
            key=lambda m: (group_order.index(definitions[m.key].group), list(definitions).index(m.key)),
        )
        faults_by_key = {f.key: f for f in module.fault_definitions()}
        handedness = d.profile.handedness
        faults = []
        for finding in d.findings:
            fault = faults_by_key[finding.key]
            joints = sorted({j.value for region in fault.focus for j in region.joints(handedness)})
            faults.append(FaultOut.of_finding(fault, finding, definitions, d.phases.get(fault.phase), joints,
                                              d.swing.shot_outcome))
        return SwingDetailOut(
            swing=SwingSummaryOut.of(d.swing),
            recording=RecordingOut.of(d.recording, (), None),
            session=SessionOut.of(d.session),
            profile=ProfileOut.of(d.profile),
            phases=[PhaseOut(key=k, label=info[k].label, description=info[k].description, frame=f)
                    for k, f in phases if k in info],
            metrics=metrics,
            siblings=list(d.siblings),
            faults=faults,
            coaching=CoachingOut.of(d.report, drills_out(module), d.phases, handedness,
                                    {f.key: f.name for f in module.fault_definitions()}),
        )

    @api.patch("/swings/{swing_id}")
    def update_swing(swing_id: int, body: SwingNotesIn) -> SwingSummaryOut:
        note = (body.feel_note or "").strip() or None
        return SwingSummaryOut.of(library.update_swing_notes(swing_id, body.shot_outcome, note))

    return api


def _draft(body: ProfileIn):
    try:
        return body.to_draft()
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _parse_view(value: str) -> CameraView:
    try:
        return CameraView(value)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown camera view {value!r}") from None


def _serve_frontend(app: FastAPI, settings: Settings) -> None:
    """Serve the built React app, falling back to index.html for client-side routes."""
    index = settings.web_dist / "index.html"
    app.mount("/assets", StaticFiles(directory=settings.web_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        candidate = (settings.web_dist / path).resolve()
        if path and candidate.is_file() and settings.web_dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)
