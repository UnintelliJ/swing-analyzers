"""Repositories: the only code that writes SQL. Parameterized queries only.

Each repository wraps one connection (one transaction), created by the
service layer with Database.transaction().
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from swing.domain.body import Handedness
from swing.domain.coaching import ReportSource
from swing.domain.metrics import MetricValue
from swing.domain.records import (
    CameraView,
    CaptureSettings,
    Profile,
    ProfileDraft,
    Recording,
    RecordingStatus,
    Session,
    ShotOutcome,
    Sport,
    Swing,
    VideoInfo,
)
from swing.sports.base import RecordingAnalysis


class ConflictError(Exception):
    """A uniqueness rule was broken (e.g. two profiles with the same name)."""


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _ts(value: datetime) -> str:
    return value.isoformat()


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


class ProfileRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection

    def add(self, draft: ProfileDraft) -> Profile:
        """Raises ConflictError if the name is taken."""
        created = utc_now()
        try:
            cursor = self._c.execute(
                "INSERT INTO profile (name, handedness, height_cm, handicap, typical_miss, goals, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (draft.name, draft.handedness.value, draft.height_cm, draft.handicap,
                 draft.typical_miss, draft.goals, _ts(created)),
            )
        except sqlite3.IntegrityError as exc:
            raise _conflict(exc, draft.name) from exc
        return Profile(int(cursor.lastrowid), draft, created)

    def update(self, profile_id: int, draft: ProfileDraft) -> Profile | None:
        """Raises ConflictError if the new name is taken."""
        try:
            cursor = self._c.execute(
                "UPDATE profile SET name = ?, handedness = ?, height_cm = ?, handicap = ?, "
                "typical_miss = ?, goals = ? WHERE id = ?",
                (draft.name, draft.handedness.value, draft.height_cm, draft.handicap,
                 draft.typical_miss, draft.goals, profile_id),
            )
        except sqlite3.IntegrityError as exc:
            raise _conflict(exc, draft.name) from exc
        return self.get(profile_id) if cursor.rowcount else None

    def get(self, profile_id: int) -> Profile | None:
        row = self._c.execute("SELECT * FROM profile WHERE id = ?", (profile_id,)).fetchone()
        return _profile(row) if row else None

    def list(self) -> list[Profile]:
        rows = self._c.execute("SELECT * FROM profile ORDER BY name COLLATE NOCASE").fetchall()
        return [_profile(r) for r in rows]

    def delete(self, profile_id: int) -> bool:
        return self._c.execute("DELETE FROM profile WHERE id = ?", (profile_id,)).rowcount > 0


@dataclass(frozen=True)
class SessionSummary:
    session: Session
    recording_count: int
    swing_count: int


class SessionRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection

    def add(self, profile_id: int, sport: Sport, location: str | None, notes: str | None,
            started_at: datetime | None = None) -> Session:
        started = started_at or utc_now()
        cursor = self._c.execute(
            "INSERT INTO practice_session (profile_id, sport, started_at, location, notes) VALUES (?, ?, ?, ?, ?)",
            (profile_id, sport.value, _ts(started), location, notes),
        )
        return Session(int(cursor.lastrowid), profile_id, sport, started, location, notes)

    def get(self, session_id: int) -> Session | None:
        row = self._c.execute("SELECT * FROM practice_session WHERE id = ?", (session_id,)).fetchone()
        return _session(row) if row else None

    def list_for_profile(self, profile_id: int) -> list[SessionSummary]:
        rows = self._c.execute(
            """
            SELECT s.*,
                   (SELECT COUNT(*) FROM recording r WHERE r.session_id = s.id) AS recording_count,
                   (SELECT COUNT(*) FROM swing w JOIN recording r ON r.id = w.recording_id
                     WHERE r.session_id = s.id) AS swing_count
              FROM practice_session s
             WHERE s.profile_id = ?
             ORDER BY s.started_at DESC, s.id DESC
            """,
            (profile_id,),
        ).fetchall()
        return [SessionSummary(_session(r), r["recording_count"], r["swing_count"]) for r in rows]

    def delete(self, session_id: int) -> bool:
        return self._c.execute("DELETE FROM practice_session WHERE id = ?", (session_id,)).rowcount > 0


class RecordingRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection

    def add(self, session_id: int, capture: CaptureSettings, original_name: str) -> Recording:
        created = utc_now()
        cursor = self._c.execute(
            "INSERT INTO recording (session_id, camera_view, club, fps_override, original_name, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
            (session_id, capture.camera_view.value if capture.camera_view else None, capture.club,
             capture.fps_override, original_name, _ts(created)),
        )
        recording = self.get(int(cursor.lastrowid))
        assert recording is not None
        return recording

    def get(self, recording_id: int) -> Recording | None:
        row = self._c.execute("SELECT * FROM recording WHERE id = ?", (recording_id,)).fetchone()
        return _recording(row) if row else None

    def list_for_session(self, session_id: int) -> list[Recording]:
        rows = self._c.execute(
            "SELECT * FROM recording WHERE session_id = ? ORDER BY id", (session_id,)
        ).fetchall()
        return [_recording(r) for r in rows]

    def owner(self, recording_id: int) -> tuple[Session, Profile] | None:
        """The session and profile a recording belongs to."""
        row = self._c.execute(
            "SELECT session_id FROM recording WHERE id = ?", (recording_id,)
        ).fetchone()
        if not row:
            return None
        session = SessionRepository(self._c).get(row["session_id"])
        assert session is not None  # foreign key
        profile = ProfileRepository(self._c).get(session.profile_id)
        assert profile is not None
        return session, profile

    def claim(self, recording_id: int) -> bool:
        """PENDING -> PROCESSING, atomically. False if it wasn't pending."""
        cursor = self._c.execute(
            "UPDATE recording SET status = 'processing', error = NULL WHERE id = ? AND status = 'pending'",
            (recording_id,),
        )
        return cursor.rowcount == 1

    def requeue(self, recording_id: int) -> bool:
        """FAILED or ANALYZED -> PENDING (retry / re-analyze). False otherwise."""
        cursor = self._c.execute(
            "UPDATE recording SET status = 'pending', error = NULL "
            "WHERE id = ? AND status IN ('failed', 'analyzed')",
            (recording_id,),
        )
        return cursor.rowcount == 1

    def set_camera_view(self, recording_id: int, view: CameraView | None) -> bool:
        """Record the user's choice of camera view (None = detect automatically)."""
        cursor = self._c.execute(
            "UPDATE recording SET camera_view = ?, view_detected = 0 WHERE id = ? AND status <> 'processing'",
            (view.value if view else None, recording_id),
        )
        return cursor.rowcount == 1

    def set_real_fps(self, recording_id: int, fps: float | None) -> bool:
        """Record the real-time fps the user says the clip was filmed at (None = detect)."""
        if fps is not None and not 1 <= fps <= 2000:
            raise ValueError("fps must be between 1 and 2000")
        cursor = self._c.execute(
            "UPDATE recording SET fps_override = ? WHERE id = ? AND status <> 'processing'",
            (fps, recording_id),
        )
        return cursor.rowcount == 1

    def recover_interrupted(self) -> list[int]:
        """After a crash: PROCESSING -> PENDING. Returns every pending id, oldest first."""
        self._c.execute("UPDATE recording SET status = 'pending' WHERE status = 'processing'")
        rows = self._c.execute("SELECT id FROM recording WHERE status = 'pending' ORDER BY id").fetchall()
        return [r["id"] for r in rows]

    def mark_failed(self, recording_id: int, error: str) -> None:
        self._c.execute(
            "UPDATE recording SET status = 'failed', error = ? WHERE id = ?",
            (error[:1000] or "Unknown error", recording_id),
        )

    def save_analysis(self, recording_id: int, video: VideoInfo, analysis: RecordingAnalysis,
                      slowmo_factor: float = 1.0) -> None:
        """Store a fresh analysis and mark the recording ANALYZED.

        A new swing that covers the same frames as an existing one updates that
        row in place, so its id, the golfer's notes and any Claude reports
        survive re-analysis. Old swings with no match are removed.
        """
        previous = SwingRepository(self._c).list_for_recording(recording_id)
        # Park the old indexes out of the way so renumbering can't hit the UNIQUE constraint.
        self._c.execute("UPDATE swing SET swing_index = -1 - swing_index WHERE recording_id = ?", (recording_id,))
        kept: set[int] = set()
        for index, swing in enumerate(analysis.swings):
            match = _same_swing([s for s in previous if s.id not in kept], swing.start_frame, swing.end_frame)
            if match is not None:
                swing_id = match.id
                kept.add(swing_id)
                self._c.execute(
                    "UPDATE swing SET swing_index = ?, start_frame = ?, end_frame = ?, phase_confidence = ? "
                    "WHERE id = ?",
                    (index, swing.start_frame, swing.end_frame, swing.timeline.confidence, swing_id),
                )
                self._c.execute("DELETE FROM phase_marker WHERE swing_id = ?", (swing_id,))
                self._c.execute("DELETE FROM metric_value WHERE swing_id = ?", (swing_id,))
            else:
                cursor = self._c.execute(
                    "INSERT INTO swing (recording_id, swing_index, start_frame, end_frame, phase_confidence) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (recording_id, index, swing.start_frame, swing.end_frame, swing.timeline.confidence),
                )
                swing_id = int(cursor.lastrowid)
                kept.add(swing_id)
            self._c.executemany(
                "INSERT INTO phase_marker (swing_id, phase, frame_index) VALUES (?, ?, ?)",
                [(swing_id, phase.value, frame) for phase, frame in swing.timeline.items()],
            )
            self._c.executemany(
                "INSERT INTO metric_value (swing_id, metric_key, value, confidence) VALUES (?, ?, ?, ?)",
                [(swing_id, m.key, m.value, m.confidence) for m in swing.metrics],
            )
        self._c.execute("DELETE FROM swing WHERE recording_id = ? AND swing_index < 0", (recording_id,))
        self._c.execute(
            "UPDATE recording SET status = 'analyzed', error = NULL, camera_view = ?, view_detected = ?, "
            "fps = ?, frame_count = ?, width = ?, height = ?, analyzed_at = ?, slowmo_factor = ? WHERE id = ?",
            (analysis.view.value, int(analysis.view_detected), video.fps, video.frame_count,
             video.width, video.height, _ts(utc_now()), slowmo_factor, recording_id),
        )

    def delete(self, recording_id: int) -> bool:
        return self._c.execute("DELETE FROM recording WHERE id = ?", (recording_id,)).rowcount > 0


class SwingRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection

    def get(self, swing_id: int) -> Swing | None:
        row = self._c.execute("SELECT * FROM swing WHERE id = ?", (swing_id,)).fetchone()
        return _swing(row) if row else None

    def list_for_recording(self, recording_id: int) -> list[Swing]:
        rows = self._c.execute(
            "SELECT * FROM swing WHERE recording_id = ? ORDER BY swing_index", (recording_id,)
        ).fetchall()
        return [_swing(r) for r in rows]

    def phases(self, swing_id: int) -> dict[str, int]:
        rows = self._c.execute(
            "SELECT phase, frame_index FROM phase_marker WHERE swing_id = ? ORDER BY frame_index", (swing_id,)
        ).fetchall()
        return {r["phase"]: r["frame_index"] for r in rows}

    def metrics(self, swing_id: int) -> list[MetricValue]:
        rows = self._c.execute(
            "SELECT metric_key, value, confidence FROM metric_value WHERE swing_id = ?", (swing_id,)
        ).fetchall()
        return [MetricValue(r["metric_key"], r["value"], r["confidence"]) for r in rows]

    def recent_for_profile(self, profile_id: int, limit: int, exclude: int | None = None) -> list[int]:
        """Ids of a golfer's most recent analyzed swings, newest session first."""
        rows = self._c.execute(
            """
            SELECT w.id FROM swing w
              JOIN recording r ON r.id = w.recording_id
              JOIN practice_session s ON s.id = r.session_id
             WHERE s.profile_id = ? AND r.status = 'analyzed' AND w.id IS NOT ?
             ORDER BY s.started_at DESC, w.id DESC
             LIMIT ?
            """,
            (profile_id, exclude, limit),
        ).fetchall()
        return [r["id"] for r in rows]

    def update_notes(self, swing_id: int, outcome: ShotOutcome | None, feel_note: str | None) -> bool:
        cursor = self._c.execute(
            "UPDATE swing SET shot_outcome = ?, feel_note = ? WHERE id = ?",
            (outcome.value if outcome else None, feel_note, swing_id),
        )
        return cursor.rowcount == 1


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass(frozen=True)
class StoredReport:
    """A Claude analysis row. `payload` is the validated JSON once status is 'done'.

    `subject_id` is the swing (coaching reports) or the golfer (progress reviews).
    """

    id: int
    subject_id: int
    source: ReportSource
    status: str  # running | done | failed
    error: str | None
    model: str | None
    payload: dict | None
    usage: Usage | None
    created_at: datetime
    finished_at: datetime | None

    @property
    def swing_id(self) -> int:
        return self.subject_id


class _AnalysisRows:
    """Running -> done | failed rows of Claude output about one subject.

    Subclasses fix TABLE and SUBJECT as class constants. They are never user
    input, which is what makes interpolating them into SQL safe.
    """

    TABLE: str
    SUBJECT: str

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection

    def start(self, subject_id: int, source: ReportSource) -> StoredReport:
        if source is ReportSource.RULES:
            raise ValueError("rule reports are derived, not stored")
        cursor = self._c.execute(
            f"INSERT INTO {self.TABLE} ({self.SUBJECT}, source, status, created_at) VALUES (?, ?, 'running', ?)",
            (subject_id, source.value, _ts(utc_now())),
        )
        report = self.get(int(cursor.lastrowid))
        assert report is not None
        return report

    def finish(self, report_id: int, payload: dict, model: str | None, usage: Usage | None) -> None:
        self._c.execute(
            f"UPDATE {self.TABLE} SET status = 'done', error = NULL, payload_json = ?, model = ?, "
            "input_tokens = ?, output_tokens = ?, cost_usd = ?, finished_at = ? WHERE id = ?",
            (json.dumps(payload, sort_keys=True), model, usage.input_tokens if usage else None,
             usage.output_tokens if usage else None, usage.cost_usd if usage else None,
             _ts(utc_now()), report_id),
        )

    def fail(self, report_id: int, error: str) -> None:
        self._c.execute(
            f"UPDATE {self.TABLE} SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
            (error[:2000] or "Unknown error", _ts(utc_now()), report_id),
        )

    def fail_interrupted(self) -> int:
        """After a restart nothing is still running: mark leftovers failed."""
        return self._c.execute(
            f"UPDATE {self.TABLE} SET status = 'failed', error = 'Interrupted by a restart', finished_at = ? "
            "WHERE status = 'running'",
            (_ts(utc_now()),),
        ).rowcount

    def get(self, report_id: int) -> StoredReport | None:
        row = self._c.execute(f"SELECT * FROM {self.TABLE} WHERE id = ?", (report_id,)).fetchone()
        return self._row(row) if row else None

    def list_for(self, subject_id: int) -> list[StoredReport]:
        rows = self._c.execute(
            f"SELECT * FROM {self.TABLE} WHERE {self.SUBJECT} = ? ORDER BY created_at DESC, id DESC", (subject_id,)
        ).fetchall()
        return [self._row(r) for r in rows]

    def delete(self, report_id: int) -> bool:
        return self._c.execute(f"DELETE FROM {self.TABLE} WHERE id = ?", (report_id,)).rowcount > 0

    def _row(self, row: sqlite3.Row) -> StoredReport:
        usage = None
        if row["input_tokens"] is not None:
            usage = Usage(row["input_tokens"], row["output_tokens"] or 0, row["cost_usd"] or 0.0)
        created = _dt(row["created_at"])
        assert created is not None
        return StoredReport(
            id=row["id"], subject_id=row[self.SUBJECT], source=ReportSource(row["source"]), status=row["status"],
            error=row["error"], model=row["model"],
            payload=json.loads(row["payload_json"]) if row["payload_json"] else None,
            usage=usage, created_at=created, finished_at=_dt(row["finished_at"]),
        )


class ReportRepository(_AnalysisRows):
    """Claude's analyses of one swing."""

    TABLE = "coaching_report"
    SUBJECT = "swing_id"

    def list_for_swing(self, swing_id: int) -> list[StoredReport]:
        return self.list_for(swing_id)


class ProgressReviewRepository(_AnalysisRows):
    """Claude's reviews of a golfer's progress across sessions."""

    TABLE = "progress_review"
    SUBJECT = "profile_id"


@dataclass(frozen=True)
class DrillAssignment:
    id: int
    profile_id: int
    drill_key: str | None
    custom: dict | None  # frozen copy of a custom drill (see swing.coaching.deep)
    fault_key: str | None
    report_id: int | None
    status: str  # active | done | dropped
    note: str | None
    assigned_at: datetime
    closed_at: datetime | None
    practice_count: int
    last_practiced: datetime | None


class DrillAssignmentRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection

    def add(self, profile_id: int, drill_key: str | None, custom: dict | None, fault_key: str | None,
            report_id: int | None) -> DrillAssignment:
        """Raises ConflictError if that library drill is already active for this golfer."""
        try:
            cursor = self._c.execute(
                "INSERT INTO drill_assignment (profile_id, drill_key, custom_json, fault_key, report_id, assigned_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (profile_id, drill_key, json.dumps(custom, sort_keys=True) if custom else None, fault_key,
                 report_id, _ts(utc_now())),
            )
        except sqlite3.IntegrityError as exc:
            if "drill_assignment" in str(exc) and "UNIQUE" in str(exc):
                raise ConflictError("that drill is already on the list") from exc
            raise
        assignment = self.get(int(cursor.lastrowid))
        assert assignment is not None
        return assignment

    def get(self, assignment_id: int) -> DrillAssignment | None:
        row = self._c.execute(_ASSIGNMENT_SELECT + " WHERE a.id = ? GROUP BY a.id", (assignment_id,)).fetchone()
        return _assignment(row) if row else None

    def list_for_profile(self, profile_id: int) -> list[DrillAssignment]:
        rows = self._c.execute(
            _ASSIGNMENT_SELECT + " WHERE a.profile_id = ? GROUP BY a.id "
            "ORDER BY a.status = 'active' DESC, a.assigned_at DESC, a.id DESC",
            (profile_id,),
        ).fetchall()
        return [_assignment(r) for r in rows]

    def set_status(self, assignment_id: int, status: str) -> bool:
        """Raises ConflictError when reactivating a drill that's already active again."""
        try:
            cursor = self._c.execute(
                "UPDATE drill_assignment SET status = ?, closed_at = CASE WHEN ? = 'active' THEN NULL ELSE ? END "
                "WHERE id = ?",
                (status, status, _ts(utc_now()), assignment_id),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("that drill is already active") from exc
        return cursor.rowcount == 1

    def log_practice(self, assignment_id: int, note: str | None) -> None:
        self._c.execute(
            "INSERT INTO drill_practice (assignment_id, practiced_at, note) VALUES (?, ?, ?)",
            (assignment_id, _ts(utc_now()), note),
        )

    def delete(self, assignment_id: int) -> bool:
        return self._c.execute("DELETE FROM drill_assignment WHERE id = ?", (assignment_id,)).rowcount > 0


_ASSIGNMENT_SELECT = """
    SELECT a.*, COUNT(p.id) AS practice_count, MAX(p.practiced_at) AS last_practiced
      FROM drill_assignment a
      LEFT JOIN drill_practice p ON p.assignment_id = a.id
"""


def _assignment(row: sqlite3.Row) -> DrillAssignment:
    assigned = _dt(row["assigned_at"])
    assert assigned is not None
    return DrillAssignment(
        id=row["id"], profile_id=row["profile_id"], drill_key=row["drill_key"],
        custom=json.loads(row["custom_json"]) if row["custom_json"] else None, fault_key=row["fault_key"],
        report_id=row["report_id"], status=row["status"], note=row["note"], assigned_at=assigned,
        closed_at=_dt(row["closed_at"]), practice_count=row["practice_count"],
        last_practiced=_dt(row["last_practiced"]),
    )


def _same_swing(previous: list[Swing], start: int, end: int) -> Swing | None:
    """The old swing that is clearly the same swing: overlapping at least half of the shorter range."""
    best, best_overlap = None, 0
    for old in previous:
        overlap = min(end, old.end_frame) - max(start, old.start_frame)
        shorter = min(end - start, old.end_frame - old.start_frame)
        if overlap > best_overlap and overlap * 2 >= shorter:
            best, best_overlap = old, overlap
    return best


# --- row mapping ------------------------------------------------------------


def _conflict(exc: sqlite3.IntegrityError, name: str) -> Exception:
    if "UNIQUE" in str(exc) and "profile.name" in str(exc):
        return ConflictError(f"a profile named {name!r} already exists")
    return exc


def _profile(row: sqlite3.Row) -> Profile:
    draft = ProfileDraft(
        name=row["name"],
        handedness=Handedness(row["handedness"]),
        height_cm=row["height_cm"],
        handicap=row["handicap"],
        typical_miss=row["typical_miss"],
        goals=row["goals"],
    )
    created = _dt(row["created_at"])
    assert created is not None
    return Profile(row["id"], draft, created)


def _session(row: sqlite3.Row) -> Session:
    started = _dt(row["started_at"])
    assert started is not None
    return Session(row["id"], row["profile_id"], Sport(row["sport"]), started, row["location"], row["notes"])


def _recording(row: sqlite3.Row) -> Recording:
    capture = CaptureSettings(
        camera_view=CameraView(row["camera_view"]) if row["camera_view"] else None,
        club=row["club"],
        fps_override=row["fps_override"],
    )
    video = None
    if row["fps"] is not None:
        video = VideoInfo(row["fps"], row["frame_count"], row["width"], row["height"])
    created = _dt(row["created_at"])
    assert created is not None
    return Recording(
        id=row["id"],
        session_id=row["session_id"],
        capture=capture,
        original_name=row["original_name"],
        status=RecordingStatus(row["status"]),
        error=row["error"],
        video=video,
        created_at=created,
        view_detected=bool(row["view_detected"]),
        slowmo_factor=row["slowmo_factor"],
    )


def _swing(row: sqlite3.Row) -> Swing:
    return Swing(
        id=row["id"],
        recording_id=row["recording_id"],
        index=row["swing_index"],
        start_frame=row["start_frame"],
        end_frame=row["end_frame"],
        phase_confidence=row["phase_confidence"],
        shot_outcome=ShotOutcome(row["shot_outcome"]) if row["shot_outcome"] else None,
        feel_note=row["feel_note"],
    )
