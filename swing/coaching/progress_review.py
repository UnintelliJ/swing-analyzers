"""Claude's review of a golfer's progress across sessions.

Same pattern as swing reports (deep.py / deep_service.py): one strict
schema for the in-app call and Claude Code's review.json, one validator,
stored rows that are running -> done | failed.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from swing.analysis.progress import Progress, default_view, progress
from swing.coaching.claude_api import NO_CREDENTIALS, ClaudeFailed, ClaudeTransport, ClaudeUnavailable
from swing.coaching.deep import AnalysisFormatError, Catalogue
from swing.coaching.drill_service import AssignedDrill, DrillService
from swing.domain.coaching import ReportSource
from swing.domain.records import CameraView, Sport
from swing.services import NotFound, SwingLibrary
from swing.sports.base import SportModule
from swing.sports.registry import module_for
from swing.storage.db import Database
from swing.storage.repositories import ProgressReviewRepository, StoredReport

log = logging.getLogger(__name__)
REVIEW_FILE = "review.json"
SPORT = Sport.GOLF
HISTORY = 300

_METHOD = """\
You are an experienced golf coach reviewing a golfer's progress across practice sessions.

You get a summary, not videos: for each camera view, every metric's per-session median with its
typical (rule-of-thumb) range, a computed comparison of the latest session against earlier ones
(robust to swing-to-swing noise), how often each fault was confidently flagged per session, ball
flight tags, the drills the golfer is working on with practice counts and before/after effects,
and their goals.

How to review:
- Lead with what matters for their goals and their usual miss. Be honest: if nothing moved, say so.
- Separate signal from noise. A change marked "steady" by the comparison isn't progress; one
  session with few swings is weak evidence. Say how confident you are.
- Judge each active drill: keep it (working or too early to tell), stop it (not helping after a fair
  trial, or no longer needed), or start a new one (drill_key from the library). Base it on the
  before/after effects and practice counts, not hope.
- Pick ONE focus for the next two weeks (fault_key from the catalogue when it fits, otherwise "").
- plan: 3 to 6 concrete steps across the next two weeks: sessions, reps, what to film and check.
- film_next: views or clips that would make the next review more certain. It can be empty.
- Tone: encouraging, plain language, second person. Headline under 20 words.

Respond with JSON only, matching the provided schema."""


def review_system_prompt(module: SportModule) -> str:
    faults = [{"key": f.key, "name": f.name, "summary": f.summary} for f in module.fault_definitions()]
    drills = [{"key": d.key, "name": d.name, "summary": d.summary} for d in module.drill_library().all()]
    dump = lambda v: json.dumps(v, indent=1, sort_keys=True, ensure_ascii=False)  # noqa: E731
    return f"{_METHOD}\n\nFault catalogue:\n{dump(faults)}\n\nDrill library:\n{dump(drills)}"


def review_schema(catalogue: Catalogue) -> dict[str, Any]:
    def obj(properties: dict[str, Any]) -> dict[str, Any]:
        return {"type": "object", "properties": properties, "required": list(properties),
                "additionalProperties": False}
    text, texts = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
    return obj({
        "headline": text,
        "trends": {"type": "array", "items": obj({
            "subject": text,
            "direction": {"type": "string", "enum": ["better", "worse", "steady", "new"]},
            "note": text,
        })},
        "working": texts,
        "not_working": texts,
        "focus_next": obj({
            "fault_key": {"type": "string", "enum": ["", *catalogue.fault_keys]},
            "name": text,
            "why": text,
        }),
        "drills": {"type": "array", "items": obj({
            "drill_key": {"type": "string", "enum": list(catalogue.drill_keys)},
            "action": {"type": "string", "enum": ["keep", "start", "stop"]},
            "reason": text,
        })},
        "plan": texts,
        "film_next": texts,
        "caveats": texts,
    })


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Trend(_Strict):
    subject: str = Field(min_length=1)
    direction: Literal["better", "worse", "steady", "new"]
    note: str


class Focus(_Strict):
    fault_key: str
    name: str = Field(min_length=1)
    why: str = Field(min_length=1)


class DrillDecision(_Strict):
    drill_key: str
    action: Literal["keep", "start", "stop"]
    reason: str = Field(min_length=1)


class Review(_Strict):
    headline: str = Field(min_length=1, max_length=300)
    trends: list[Trend] = Field(max_length=10)
    working: list[str] = Field(max_length=6)
    not_working: list[str] = Field(max_length=6)
    focus_next: Focus
    drills: list[DrillDecision] = Field(max_length=6)
    plan: list[str] = Field(min_length=1, max_length=8)
    film_next: list[str] = Field(max_length=4)
    caveats: list[str] = Field(max_length=6)


def validate_review(payload: Any, catalogue: Catalogue) -> Review:
    """Raises AnalysisFormatError listing every problem."""
    try:
        review = Review.model_validate(payload)
    except ValidationError as exc:
        problems = (f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise AnalysisFormatError("; ".join(problems)) from exc
    problems = []
    if review.focus_next.fault_key and review.focus_next.fault_key not in catalogue.fault_keys:
        problems.append(f"focus_next.fault_key: {review.focus_next.fault_key!r} isn't in the fault catalogue")
    for i, d in enumerate(review.drills):
        if d.drill_key not in catalogue.drill_keys:
            problems.append(f"drills.{i}.drill_key: {d.drill_key!r} isn't in the drill library")
    if problems:
        raise AnalysisFormatError("; ".join(problems))
    return review


# --- facts ---------------------------------------------------------------------------


def review_facts(profile: Any, progresses: list[Progress], drills: list[AssignedDrill],
                 module: SportModule) -> dict[str, Any]:
    """The golfer's progress as JSON. No names: this may go to Anthropic's API."""
    metric_defs = {m.key: m for m in module.metric_definitions()}
    fault_names = {f.key: f.name for f in module.fault_definitions()}
    views = []
    for p in progresses:
        sessions = {s.id: s for s in p.sessions}
        views.append({
            "camera_view": p.view.value,
            "sessions": [{"date": s.started_at.date().isoformat(), "location": s.location, "swings": s.swings}
                         for s in p.sessions],
            "metrics": [{
                "key": m.key, "label": metric_defs[m.key].label, "unit": metric_defs[m.key].unit.value,
                "typical": [metric_defs[m.key].typical.low, metric_defs[m.key].typical.high]
                if metric_defs[m.key].typical else None,
                "session_medians": [round(s.median, 2) for s in m.sessions],
                "latest_vs_earlier": {
                    "verdict": m.change.verdict.value, "earlier_median": round(m.change.baseline, 2),
                    "latest_median": round(m.change.recent, 2), "swing_to_swing_spread": round(m.change.spread, 2),
                } if m.change else None,
            } for m in p.metrics],
            "faults_per_session": [{
                "fault_key": f.key, "name": fault_names.get(f.key, f.key),
                "per_session": [f"{hits}/{total}" for _, hits, total in f.by_session],
                "overall_share": round(f.overall, 2),
            } for f in p.faults],
            "ball_flight": dict(p.outcomes),
            "session_dates_in_order": [sessions[s.id].started_at.date().isoformat() for s in p.sessions],
        })
    return {
        "golfer": {
            "handedness": profile.draft.handedness.value, "handicap": profile.draft.handicap,
            "typical_miss": profile.draft.typical_miss, "goals": profile.draft.goals,
        },
        "views": views,
        "drills": [{
            "drill_key": d.assignment.drill_key, "name": d.drill.name, "status": d.assignment.status,
            "for_fault": d.assignment.fault_key, "started": d.assignment.assigned_at.date().isoformat(),
            "times_practised": d.assignment.practice_count,
            "effects": [{"metric": e.metric_key, "before_median": e.before, "after_median": e.after,
                         "swings_before": e.before_swings, "swings_after": e.after_swings,
                         "verdict": e.verdict.value if e.verdict else "not enough swings yet"}
                        for e in d.effects],
        } for d in drills],
    }


# --- service -------------------------------------------------------------------------


@dataclass(frozen=True)
class ReviewView:
    stored: StoredReport
    review: Review | None
    problem: str | None


class ProgressReviewService:
    def __init__(self, db: Database, library: SwingLibrary, drills: DrillService, exports: Path,
                 transport: Callable[[], ClaudeTransport], executor: Executor,
                 has_credentials: Callable[[], bool]) -> None:
        self._db = db
        self._library = library
        self._drills = drills
        self._exports = exports
        self._transport = transport
        self._executor = executor
        self._has_credentials = has_credentials

    def recover(self) -> None:
        with self._db.transaction(write=True) as c:
            ProgressReviewRepository(c).fail_interrupted()

    def facts(self, profile_id: int) -> dict[str, Any]:
        profile = self._library.get_profile(profile_id)  # NotFound
        module = module_for(SPORT)
        history = [d for d in self._library.history(profile_id, limit=HISTORY) if d.session.sport is SPORT]
        if not history:
            raise NotFound("this golfer has no analyzed swings yet")
        views = [v for v in CameraView if any(d.recording.capture.camera_view is v for d in history)]
        views.sort(key=lambda v: v is not default_view(history))  # main view first
        return review_facts(profile, [progress(history, module, v) for v in views],
                            self._drills.list(profile_id), module)

    def start(self, profile_id: int) -> StoredReport:
        facts = self.facts(profile_id)
        if not self._has_credentials():
            raise ClaudeUnavailable(NO_CREDENTIALS)
        with self._db.transaction(write=True) as c:
            stored = ProgressReviewRepository(c).start(profile_id, ReportSource.CLAUDE_API)
        self._executor.submit(self._run, stored.id, facts)
        return stored

    def _run(self, review_id: int, facts: dict[str, Any]) -> None:
        module = module_for(SPORT)
        catalogue = Catalogue.of(module)
        try:
            content = [{"type": "text", "text": "Here is the golfer's progress.\n\n" + json.dumps(facts, indent=1)},
                       {"type": "text", "text": "Write the review now, as JSON matching the schema."}]
            reply = self._transport().complete(review_system_prompt(module), content, review_schema(catalogue))
            payload = json.loads(reply.text)
            validate_review(payload, catalogue)
            with self._db.transaction(write=True) as c:
                ProgressReviewRepository(c).finish(review_id, payload, reply.model, reply.usage)
        except (ClaudeUnavailable, ClaudeFailed, AnalysisFormatError) as exc:
            self._fail(review_id, str(exc))
        except json.JSONDecodeError:
            self._fail(review_id, "Claude's answer wasn't valid JSON.")
        except Exception as exc:
            log.exception("progress review %s failed", review_id)
            self._fail(review_id, f"Unexpected error: {type(exc).__name__}: {exc}")

    def export_dir(self, profile_id: int) -> Path:
        return self._exports / f"progress-{int(profile_id)}"

    def export(self, profile_id: int) -> Path:
        facts = self.facts(profile_id)
        module = module_for(SPORT)
        directory = self.export_dir(profile_id)
        directory.mkdir(parents=True, exist_ok=True)
        _write(directory / "progress.json", json.dumps(facts, indent=2, ensure_ascii=False))
        _write(directory / "review.schema.json", json.dumps(review_schema(Catalogue.of(module)), indent=2))
        _write(directory / "instructions.md",
               f"# Progress review: golfer {profile_id}\n\n{review_system_prompt(module)}\n\n## Files\n\n"
               "- `progress.json`: the golfer's progress summary.\n"
               "- `review.schema.json`: the exact JSON shape to write.\n"
               f"- Write `{REVIEW_FILE}` here, then run `uv run python -m swing import-progress {profile_id}`.\n")
        return directory

    def import_review(self, profile_id: int) -> StoredReport:
        self._library.get_profile(profile_id)
        path = self.export_dir(profile_id) / REVIEW_FILE
        if not path.is_file():
            raise FileNotFoundError(f"no {REVIEW_FILE} in {path.parent}; ask Claude Code to review progress")
        try:
            payload = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            raise AnalysisFormatError(f"{REVIEW_FILE} isn't valid JSON: {exc}") from exc
        validate_review(payload, Catalogue.of(module_for(SPORT)))
        with self._db.transaction(write=True) as c:
            repo = ProgressReviewRepository(c)
            stored = repo.start(profile_id, ReportSource.CLAUDE_CODE)
            repo.finish(stored.id, payload, "Claude Code", None)
            result = repo.get(stored.id)
        assert result is not None
        return result

    def reviews(self, profile_id: int) -> list[ReviewView]:
        self._library.get_profile(profile_id)
        catalogue = Catalogue.of(module_for(SPORT))
        with self._db.transaction() as c:
            stored = ProgressReviewRepository(c).list_for(profile_id)
        views = []
        for s in stored:
            if s.status != "done" or s.payload is None:
                views.append(ReviewView(s, None, s.error))
                continue
            try:
                views.append(ReviewView(s, validate_review(s.payload, catalogue), None))
            except AnalysisFormatError as exc:
                views.append(ReviewView(s, None, f"This review no longer matches the catalogue: {exc}"))
        return views

    def delete(self, review_id: int) -> None:
        with self._db.transaction(write=True) as c:
            if not ProgressReviewRepository(c).delete(review_id):
                raise NotFound(f"review {review_id} not found")

    def _fail(self, review_id: int, message: str) -> None:
        with self._db.transaction(write=True) as c:
            ProgressReviewRepository(c).fail(review_id, message)


def _write(path: Path, text: str) -> None:
    partial = path.with_name(path.name + ".partial")
    partial.write_text(text)
    os.replace(partial, path)
