"""Turning a coaching report into teach-tape content (what the tape says)."""

from __future__ import annotations

import re
from pathlib import Path

from swing.coaching.rules import format_value
from swing.domain.body import Joint
from swing.domain.coaching import CoachingReport, Drill, ReportSource
from swing.domain.diagnosis import FaultFinding
from swing.render.frames import SwingFootage
from swing.render.teach_tape import (
    Marker,
    TapeContent,
    TapeDrill,
    TapeFocus,
    TapeInfo,
    TapeObservation,
    render_teach_tape,
)
from swing.services import SwingDetail
from swing.sports.base import SportModule
from swing.sports.registry import module_for

MAX_TAPE_DRILLS = 3
MAX_EXTRA_OBSERVATIONS = 2
SETTING_LABELS = {"range": "At the range", "home": "At home", "anywhere": "Anywhere"}


def tape_content(detail: SwingDetail, report: CoachingReport, module: SportModule) -> TapeContent:
    faults = {f.key: f for f in module.fault_definitions()}
    metrics = {m.key: m for m in module.metric_definitions()}
    library = module.drill_library()
    handedness = detail.profile.handedness
    recording = detail.recording

    focus = None
    fault = faults.get(report.priority_fault or "")
    phase = report.priority_phase or (fault.phase if fault else None)
    markers = tuple(Marker(o.point[0], o.point[1], o.finding)
                    for o in report.observations if o.point is not None and o.phase == phase)[:3]
    if fault is not None or report.priority_name:
        finding = next((f for f in detail.findings if f.key == report.priority_fault), None)
        joints: tuple[Joint, ...]
        if fault is not None:
            joints = tuple(dict.fromkeys(j for r in fault.focus for j in r.joints(handedness)))
        else:
            regions = [r for o in report.observations if o.phase == phase for r in o.regions]
            joints = tuple(dict.fromkeys(j for r in regions for j in r.joints(handedness)))
        focus = TapeFocus(
            title=report.priority_name or fault.name,  # type: ignore[union-attr]
            summary=report.root_cause or (fault.summary if fault else ""),
            evidence=_evidence(finding, metrics),
            phase=phase,
            joints=joints,
            guides=frozenset(fault.guides) if fault else frozenset(),
            markers=markers,
        )

    drills = []
    for pick in report.drills[:MAX_TAPE_DRILLS]:
        drill: Drill = pick.custom if pick.custom is not None else library.get(pick.drill_key or "")
        reps = pick.reps or drill.reps
        drills.append(TapeDrill(drill.name, f"{SETTING_LABELS[drill.setting.value]} · {reps}",
                                drill.steps, drill.feel))

    extra = tuple(
        TapeObservation(o.phase, o.finding, Marker(o.point[0], o.point[1], o.finding))
        for o in report.observations if o.point is not None and o.phase != phase
    )[:MAX_EXTRA_OBSERVATIONS]

    plan = report.practice_plan or (
        f"Do {drills[0].name.lower()} before you hit balls." if drills else "Work on the drill above.",
        "Film the same angle again next session and compare.",
    )
    subtitle = " · ".join(part for part in (
        detail.session.started_at.strftime("%b %-d, %Y"),
        recording.capture.club,
        recording.capture.camera_view.label if recording.capture.camera_view else None,
    ) if part)
    from_claude = report.source is not ReportSource.RULES
    headline = report.headline if from_claude or fault is None else fault.why_it_matters.split(". ")[0] + "."
    return TapeContent(
        golfer=detail.profile.name,
        subtitle=subtitle,
        headline=headline,
        source_label="Claude's analysis" if from_claude else "Rule-based analysis",
        focus=focus,
        drills=tuple(drills),
        plan=tuple(plan) + tuple(report.film_next[:1]),
        observations=extra,
    )


class TeachTapes:
    """Renders teach tapes into one folder and finds them again for download."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def render(self, detail: SwingDetail, report: CoachingReport, footage: SwingFootage) -> TapeInfo:
        module = module_for(detail.session.sport)
        content = tape_content(detail, report, module)
        fps = detail.recording.effective_fps
        assert fps is not None  # analyzed recordings always have one
        return render_teach_tape(footage, fps, content, self._directory / tape_filename(detail))

    def path(self, filename: str) -> Path:
        """A rendered tape by file name. Raises FileNotFoundError; never escapes the folder."""
        candidate = (self._directory / Path(filename).name).resolve()
        if candidate.parent != self._directory.resolve() or candidate.suffix != ".mp4" or not candidate.is_file():
            raise FileNotFoundError(filename)
        return candidate


def tape_filename(detail: SwingDetail) -> str:
    """e.g. 'Teach tape - Owen - 2026-11-18 - swing 29.mp4' (safe for any filesystem)."""
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", detail.profile.name).strip() or "golfer"
    return f"Teach tape - {name} - {detail.session.started_at.date().isoformat()} - swing {detail.swing.id}.mp4"


def _evidence(finding: FaultFinding | None, metrics: dict) -> tuple[str, ...]:
    if finding is None:
        return ()
    lines = []
    for e in finding.evidence[:2]:
        m = metrics.get(e.metric_key)
        if m is None:
            continue
        typical = (f" (typical {format_value(m.typical.low, m.unit)} to {format_value(m.typical.high, m.unit)})"
                   if m.typical else "")
        lines.append(f"{m.label}: {format_value(e.value, m.unit)}{typical}")
    return tuple(lines)
