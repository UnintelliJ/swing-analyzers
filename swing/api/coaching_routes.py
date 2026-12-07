"""HTTP routes for Claude analyses and exports (teach tapes, Claude Code bundles)."""

from __future__ import annotations

import platform
import subprocess
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse, Response

from swing.api.schemas import ClaudeStatusOut, CoachingOut, DrillOut, ExportOut, ReportOut, TapeIn, TapeOut
from swing.app_services import Services
from swing.coaching.claude_api import ESTIMATE, MODEL, NO_CREDENTIALS
from swing.coaching.deep_service import ANALYSIS_FILE, ReportView
from swing.domain.body import Handedness
from swing.services import NotFound
from swing.sports.base import SportModule
from swing.sports.registry import module_for


def drills_out(module: SportModule) -> dict[str, DrillOut]:
    """Library drills with the faults that recommend them (derived from the fault definitions)."""
    used_by: dict[str, list[str]] = {}
    for fault in module.fault_definitions():
        for key in fault.drills:
            used_by.setdefault(key, []).append(fault.key)
    return {d.key: DrillOut.of(d, used_by.get(d.key, [])) for d in module.drill_library().all()}


def coaching_routes(services: Services) -> APIRouter:
    api = APIRouter(prefix="/api")
    library, deep, tapes = services.library, services.deep, services.tapes

    def report_out(view: ReportView, phases: dict[str, int], handedness: Handedness, module: SportModule) -> ReportOut:
        s = view.stored
        coaching = None
        if view.report is not None:
            coaching = CoachingOut.of(view.report, drills_out(module), phases, handedness,
                                      {f.key: f.name for f in module.fault_definitions()})
        return ReportOut(
            id=s.id, swing_id=s.swing_id, source=s.source.value,
            status="failed" if view.problem and s.status == "done" else s.status,  # type: ignore[arg-type]
            error=view.problem if view.problem else s.error, model=s.model,
            created_at=s.created_at, finished_at=s.finished_at,
            input_tokens=s.usage.input_tokens if s.usage else None,
            output_tokens=s.usage.output_tokens if s.usage else None,
            cost_usd=s.usage.cost_usd if s.usage else None, coaching=coaching,
        )

    def reports_for(swing_id: int) -> list[ReportOut]:
        detail = library.swing_detail(swing_id)
        module = module_for(detail.session.sport)
        return [report_out(v, detail.phases, detail.profile.handedness, module) for v in deep.reports(swing_id)]

    @api.get("/claude/status")
    def claude_status() -> ClaudeStatusOut:
        return ClaudeStatusOut(available=deep.available, model=MODEL, estimate=ESTIMATE, setup_hint=NO_CREDENTIALS)

    @api.get("/swings/{swing_id}/reports")
    def list_reports(swing_id: int) -> list[ReportOut]:
        return reports_for(swing_id)

    @api.post("/swings/{swing_id}/reports/claude", status_code=status.HTTP_202_ACCEPTED)
    def start_deep_analysis(swing_id: int) -> ReportOut:
        started = deep.start(swing_id)
        return next(r for r in reports_for(swing_id) if r.id == started.id)

    @api.post("/swings/{swing_id}/reports/export")
    def export_for_claude_code(swing_id: int) -> ExportOut:
        directory = deep.export(swing_id)
        return ExportOut(directory=str(directory), command=f"/analyze-swing {swing_id}",
                         analysis_file=str(directory / ANALYSIS_FILE))

    @api.post("/swings/{swing_id}/reports/import", status_code=status.HTTP_201_CREATED)
    def import_from_claude_code(swing_id: int) -> ReportOut:
        try:
            stored = deep.import_analysis(swing_id)
        except FileNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        return next(r for r in reports_for(swing_id) if r.id == stored.id)

    @api.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_report(report_id: int) -> Response:
        deep.delete(report_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @api.post("/swings/{swing_id}/teach-tape")
    def render_tape(swing_id: int, body: TapeIn) -> TapeOut:
        detail = library.swing_detail(swing_id)
        report = detail.report
        if body.report_id is not None:
            view = deep.report(body.report_id)
            if view.stored.swing_id != swing_id:
                raise NotFound(f"report {body.report_id} isn't about swing {swing_id}")
            if view.report is None:
                raise HTTPException(status.HTTP_409_CONFLICT, view.problem or "that report isn't finished")
            report = view.report
        info = tapes.render(detail, report, services.builder.footage(detail))
        name = info.path.name
        return TapeOut(filename=name, url=f"/api/teach-tapes/{quote(name)}",
                       duration_s=round(info.duration_s, 1), size_bytes=info.size_bytes)

    @api.get("/teach-tapes/{filename}")
    def download_tape(filename: str) -> FileResponse:
        try:
            path = tapes.path(filename)
        except FileNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such teach tape") from exc
        return FileResponse(path, media_type="video/mp4", filename=path.name)

    @api.post("/teach-tapes/{filename}/reveal", status_code=status.HTTP_204_NO_CONTENT)
    def reveal_tape(filename: str) -> Response:
        """Select the file in Finder, ready to AirDrop or drag into Messages (macOS only)."""
        try:
            path = tapes.path(filename)  # only files inside the tapes folder
        except FileNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such teach tape") from exc
        if platform.system() != "Darwin":
            raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, f"open {path.parent} to find it")
        subprocess.run(["open", "-R", str(path)], check=False, timeout=10)  # list form: no shell
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return api
