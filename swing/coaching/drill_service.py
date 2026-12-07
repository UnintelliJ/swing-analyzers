"""A golfer's drill list: assign, practise, finish, and see whether it's working."""

from __future__ import annotations

from dataclasses import dataclass

from swing.analysis.progress import DrillEffect, drill_effects
from swing.coaching.deep_service import DeepAnalysisService
from swing.domain.coaching import Drill, DrillSetting
from swing.domain.records import Sport
from swing.services import NotFound, SwingLibrary
from swing.sports.registry import module_for
from swing.storage.db import Database
from swing.storage.repositories import DrillAssignment, DrillAssignmentRepository

HISTORY_FOR_EFFECTS = 300
STATUSES = ("active", "done", "dropped")
# Drills and faults are golf's for now; a hockey drill list would key on the sport.
SPORT = Sport.GOLF


@dataclass(frozen=True)
class AssignedDrill:
    assignment: DrillAssignment
    drill: Drill
    effects: tuple[DrillEffect, ...]


class DrillService:
    def __init__(self, db: Database, library: SwingLibrary, deep: DeepAnalysisService) -> None:
        self._db = db
        self._library = library
        self._deep = deep

    def list(self, profile_id: int) -> list[AssignedDrill]:
        self._library.get_profile(profile_id)  # NotFound
        with self._db.transaction() as c:
            assignments = DrillAssignmentRepository(c).list_for_profile(profile_id)
        if not assignments:
            return []
        history = [d for d in self._library.history(profile_id, limit=HISTORY_FOR_EFFECTS) if d.session.sport is SPORT]
        module = module_for(SPORT)
        faults = {f.key: f for f in module.fault_definitions()}
        library = module.drill_library()
        result = []
        for a in assignments:
            drill = _custom(a.custom) if a.custom else library.get(a.drill_key or "")
            effects = drill_effects(a.assigned_at, faults.get(a.fault_key or ""), history, module)
            result.append(AssignedDrill(a, drill, effects))
        return result

    def assign_library(self, profile_id: int, drill_key: str, fault_key: str | None) -> DrillAssignment:
        """Raises NotFound (golfer or drill) or ConflictError (already active)."""
        self._library.get_profile(profile_id)
        module = module_for(SPORT)
        if drill_key not in module.drill_library():
            raise NotFound(f"drill {drill_key!r} not found")
        if fault_key is not None and fault_key not in {f.key for f in module.fault_definitions()}:
            raise NotFound(f"fault {fault_key!r} not found")
        with self._db.transaction(write=True) as c:
            return DrillAssignmentRepository(c).add(profile_id, drill_key, None, fault_key, None)

    def assign_from_report(self, report_id: int, drill_index: int) -> DrillAssignment:
        """Add the drill at position `drill_index` of a Claude report to that golfer's list."""
        view = self._deep.report(report_id)
        if view.report is None:
            raise NotFound(f"report {report_id} has no finished analysis")
        if not 0 <= drill_index < len(view.report.drills):
            raise NotFound(f"report {report_id} has no drill {drill_index}")
        pick = view.report.drills[drill_index]
        detail = self._library.swing_detail(view.stored.swing_id)
        custom = None
        if pick.custom is not None:
            raw = view.stored.payload["drills"][drill_index] if view.stored.payload else {}
            custom = {"name": pick.custom.name, "reason": pick.reason, "steps": list(pick.custom.steps),
                      "feel": pick.custom.feel, "reps": raw.get("reps") or pick.custom.reps}
        with self._db.transaction(write=True) as c:
            return DrillAssignmentRepository(c).add(detail.profile.id, pick.drill_key, custom, pick.fault_key,
                                                    report_id)

    def set_status(self, assignment_id: int, status: str) -> DrillAssignment:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        with self._db.transaction(write=True) as c:
            repo = DrillAssignmentRepository(c)
            if not repo.set_status(assignment_id, status):
                raise NotFound(f"drill assignment {assignment_id} not found")
            assignment = repo.get(assignment_id)
        assert assignment is not None
        return assignment

    def log_practice(self, assignment_id: int, note: str | None) -> DrillAssignment:
        with self._db.transaction(write=True) as c:
            repo = DrillAssignmentRepository(c)
            if repo.get(assignment_id) is None:
                raise NotFound(f"drill assignment {assignment_id} not found")
            repo.log_practice(assignment_id, note)
            assignment = repo.get(assignment_id)
        assert assignment is not None
        return assignment

    def delete(self, assignment_id: int) -> None:
        with self._db.transaction(write=True) as c:
            if not DrillAssignmentRepository(c).delete(assignment_id):
                raise NotFound(f"drill assignment {assignment_id} not found")


def _custom(data: dict) -> Drill:
    return Drill(key="custom", name=data["name"], summary=data.get("reason", ""), steps=tuple(data["steps"]),
                 feel=data.get("feel", ""), success="", equipment=(), reps=data.get("reps") or "As needed",
                 setting=DrillSetting.ANYWHERE)
