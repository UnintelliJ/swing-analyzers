"""Everything Claude gets about one swing: facts (JSON) and annotated key frames.

Built once and used two ways: sent to the API by the in-app Deep analysis,
or written to a folder that Claude Code analyzes (the analyze-swing skill).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from swing.coaching.deep import Catalogue, analysis_schema
from swing.coaching.prompt import system_prompt
from swing.render.frames import KeyFrame, SwingFootage, render_key_frames
from swing.services import SwingDetail, SwingLibrary
from swing.sports.base import SportModule
from swing.sports.registry import module_for
from swing.storage.media import MediaStore

HISTORY_SWINGS = 12
# Metrics worth seeing across history (one number each keeps the context small).
HISTORY_METRICS = ("tempo_ratio", "downswing_ms", "head_rise_p1_p7", "hip_depth_p1_p7",
                   "spine_angle_change_p1_p7", "pelvis_shift_p1_p7", "hand_path_p2_p6", "spine_angle_p1")


@dataclass(frozen=True)
class SwingBundle:
    swing_id: int
    module: SportModule
    facts: dict[str, Any]
    key_frames: tuple[KeyFrame, ...]


class BundleBuilder:
    def __init__(self, library: SwingLibrary, media: MediaStore) -> None:
        self._library = library
        self._media = media

    def footage(self, detail: SwingDetail) -> SwingFootage:
        """The swing's video and cleaned pose, ready to draw on."""
        recording, track = self._library.pose(detail.recording.id)
        module = module_for(detail.session.sport)
        labels = {p.key: p.label for p in module.phases()}
        return SwingFootage(
            video_path=self._library.video_file(recording.id), track=track, phases=dict(detail.phases),
            phase_labels=labels, handedness=detail.profile.handedness,
            start=detail.swing.start_frame, end=detail.swing.end_frame,
        )

    def build(self, swing_id: int) -> SwingBundle:
        detail = self._library.swing_detail(swing_id)
        module = module_for(detail.session.sport)
        key_frames = tuple(render_key_frames(self.footage(detail)))
        history = self._library.history(detail.profile.id, exclude_swing_id=swing_id, limit=HISTORY_SWINGS)
        return SwingBundle(swing_id, module, facts(detail, module, history, key_frames), key_frames)


def facts(detail: SwingDetail, module: SportModule, history: list[SwingDetail],
          key_frames: tuple[KeyFrame, ...]) -> dict[str, Any]:
    """The swing as JSON. Deliberately no names: this may be sent to Anthropic's API."""
    profile, recording, swing = detail.profile.draft, detail.recording, detail.swing
    definitions = {m.key: m for m in module.metric_definitions()}
    faults = {f.key: f for f in module.fault_definitions()}
    labels = {p.key: p.label for p in module.phases()}
    fps = recording.effective_fps or 0.0
    address = detail.phases.get("P1", swing.start_frame)

    measurements = []
    for value in detail.metrics:
        d = definitions.get(value.key)
        if d is None:
            continue
        typical = [d.typical.low, d.typical.high] if d.typical else None
        status = "no_range" if not d.typical else (
            "below" if value.value < d.typical.low else "above" if value.value > d.typical.high else "within")
        measurements.append({
            "key": d.key, "label": d.label, "value": value.value, "unit": d.unit.value, "typical": typical,
            "status": status, "confidence": round(value.confidence, 2), "compares_phases": list(d.phases),
            "sign": d.sign_note, "description": d.description,
        })

    findings = [{
        "fault_key": f.key, "name": faults[f.key].name, "severity": f.severity.value,
        "confidence": round(f.confidence, 2), "confident": f.is_confident, "phase": faults[f.key].phase,
        "evidence": [{"metric": e.metric_key, "value": e.value, "flagged_when": f"{e.direction.value} {e.onset}"}
                     for e in f.evidence],
    } for f in detail.findings]

    return {
        "golfer": {
            "handedness": profile.handedness.value,
            "height_cm": profile.height_cm,
            "handicap": profile.handicap,
            "typical_miss": profile.typical_miss,
            "goals": profile.goals,
        },
        "swing": {
            "date": detail.session.started_at.date().isoformat(),
            "club": recording.capture.club,
            "camera_view": recording.capture.camera_view.value if recording.capture.camera_view else None,
            "camera_view_detected": recording.view_detected,
            "real_time_fps": fps,
            "slow_motion_export_factor": recording.slowmo_factor,
            "phase_confidence": round(swing.phase_confidence, 2),
            "shot_outcome": swing.shot_outcome.value if swing.shot_outcome else None,
            "feel_note": swing.feel_note,
            "phases": {k: {"name": labels.get(k, k),
                           "ms_from_address": round((f - address) * 1000 / fps) if fps else None}
                       for k, f in sorted(detail.phases.items(), key=lambda kv: kv[1])},
        },
        "measurements": measurements,
        "rule_findings": findings,
        "rule_coach": {"priority_fault": detail.report.priority_fault, "headline": detail.report.headline},
        "history": [_history_item(h) for h in history],
        "key_frames": [{"phase": k.phase, "name": labels.get(k.phase, k.phase), "file": f"frames/{k.phase}.jpg"}
                       for k in key_frames],
    }


def _history_item(h: SwingDetail) -> dict[str, Any]:
    values = {m.key: m.value for m in h.metrics}
    return {
        "date": h.session.started_at.date().isoformat(),
        "club": h.recording.capture.club,
        "camera_view": h.recording.capture.camera_view.value if h.recording.capture.camera_view else None,
        "shot_outcome": h.swing.shot_outcome.value if h.swing.shot_outcome else None,
        "faults": [f.key for f in h.findings if f.is_confident][:4],
        "metrics": {k: values[k] for k in HISTORY_METRICS if k in values},
    }


# --- the Claude Code side ------------------------------------------------------------


def write_bundle(bundle: SwingBundle, directory: Path) -> Path:
    """Write the bundle for Claude Code: facts, frames, instructions and the output schema.

    Any previous analysis.json in the folder is left alone (it may be what
    the user wants to import); everything else is rewritten.
    """
    frames = directory / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    for key_frame in bundle.key_frames:
        _atomic_write(frames / f"{key_frame.phase}.jpg", key_frame.jpeg)
    catalogue = Catalogue.of(bundle.module)
    _atomic_write(directory / "bundle.json", json.dumps(bundle.facts, indent=2, ensure_ascii=False).encode())
    _atomic_write(directory / "analysis.schema.json", json.dumps(analysis_schema(catalogue), indent=2).encode())
    instructions = (
        f"# Swing {bundle.swing_id}: coaching instructions\n\n"
        f"{system_prompt(bundle.module)}\n\n"
        "## Files\n\n"
        "- `bundle.json`: the swing's facts (measurements, rule findings, history).\n"
        "- `frames/*.jpg`: annotated key frames, one per phase listed in bundle.json `key_frames`.\n"
        "- `analysis.schema.json`: the exact JSON shape to write.\n"
        "- Write your analysis to `analysis.json` in this folder, then import it with\n"
        f"  `uv run python -m swing import-analysis {bundle.swing_id}`.\n"
    )
    _atomic_write(directory / "instructions.md", instructions.encode())
    return directory


def _atomic_write(path: Path, data: bytes) -> None:
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(data)
    os.replace(partial, path)
