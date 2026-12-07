"""SwingLibrary: the application's use cases, independent of HTTP.

The API layer translates requests into these calls and results into JSON.
Every method opens its own transaction.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO

from swing.coaching.rules import CoachingInput, RuleCoach
from swing.domain.coaching import CoachingReport
from swing.domain.diagnosis import FaultFinding, detect_faults
from swing.domain.metrics import MetricValue
from swing.domain.pose import PoseTrack
from swing.domain.records import (
    CameraView,
    CaptureSettings,
    Profile,
    ProfileDraft,
    Recording,
    Session,
    ShotOutcome,
    Sport,
    Swing,
)
from swing.jobs.worker import ProgressBoard
from swing.pose.smoothing import clean
from swing.sports.registry import module_for
from swing.storage.db import Database
from swing.storage.media import MediaStore
from swing.storage.repositories import (
    ProfileRepository,
    RecordingRepository,
    SessionRepository,
    SessionSummary,
    SwingRepository,
)


class NotFound(Exception):
    """The requested record doesn't exist."""


class NotReady(Exception):
    """The record exists but isn't in a state that allows this (e.g. not analyzed yet)."""


@dataclass(frozen=True)
class RecordingDetail:
    recording: Recording
    swings: tuple[Swing, ...]
    progress: float | None  # set while the worker is processing it


@dataclass(frozen=True)
class SessionDetail:
    session: Session
    profile: Profile
    recordings: tuple[RecordingDetail, ...]


@dataclass(frozen=True)
class SwingDetail:
    swing: Swing
    recording: Recording
    session: Session
    profile: Profile
    phases: dict[str, int]
    metrics: tuple[MetricValue, ...]
    siblings: tuple[int, ...]  # all swing ids in the same recording, in order
    findings: tuple[FaultFinding, ...]  # in the order to work on them
    report: CoachingReport


class _KeepView:
    """Sentinel: re-analyze without changing the camera view."""


KEEP_VIEW = _KeepView()

class SwingLibrary:
    def __init__(self, db: Database, media: MediaStore, submit: Callable[[int], None],
                 progress: ProgressBoard) -> None:
        self._db = db
        self._media = media
        self._submit = submit
        self._progress = progress

    # --- profiles -----------------------------------------------------------

    def list_profiles(self) -> list[Profile]:
        with self._db.transaction() as c:
            return ProfileRepository(c).list()

    def create_profile(self, draft: ProfileDraft) -> Profile:
        """Raises ConflictError if the name is taken."""
        with self._db.transaction(write=True) as c:
            return ProfileRepository(c).add(draft)

    def get_profile(self, profile_id: int) -> Profile:
        with self._db.transaction() as c:
            return _found(ProfileRepository(c).get(profile_id), "profile", profile_id)

    def update_profile(self, profile_id: int, draft: ProfileDraft) -> Profile:
        with self._db.transaction(write=True) as c:
            return _found(ProfileRepository(c).update(profile_id, draft), "profile", profile_id)

    def delete_profile(self, profile_id: int) -> None:
        """Deletes the profile, its sessions, recordings and their files."""
        with self._db.transaction(write=True) as c:
            recording_ids = [
                r.id
                for s in SessionRepository(c).list_for_profile(profile_id)
                for r in RecordingRepository(c).list_for_session(s.session.id)
            ]
            if not ProfileRepository(c).delete(profile_id):
                raise NotFound(f"profile {profile_id} not found")
        for recording_id in recording_ids:  # files after the commit: a crash leaves orphans, never dangling rows
            self._media.delete(recording_id)

    # --- sessions -----------------------------------------------------------

    def list_sessions(self, profile_id: int) -> list[SessionSummary]:
        with self._db.transaction() as c:
            _found(ProfileRepository(c).get(profile_id), "profile", profile_id)
            return SessionRepository(c).list_for_profile(profile_id)

    def create_session(self, profile_id: int, sport: Sport, location: str | None, notes: str | None) -> Session:
        with self._db.transaction(write=True) as c:
            _found(ProfileRepository(c).get(profile_id), "profile", profile_id)
            return SessionRepository(c).add(profile_id, sport, location, notes)

    def session_detail(self, session_id: int) -> SessionDetail:
        with self._db.transaction() as c:
            session = _found(SessionRepository(c).get(session_id), "session", session_id)
            profile = ProfileRepository(c).get(session.profile_id)
            assert profile is not None
            swings = SwingRepository(c)
            recordings = tuple(
                RecordingDetail(r, tuple(swings.list_for_recording(r.id)), self._progress.get(r.id))
                for r in RecordingRepository(c).list_for_session(session_id)
            )
        return SessionDetail(session, profile, recordings)

    def delete_session(self, session_id: int) -> None:
        with self._db.transaction(write=True) as c:
            recording_ids = [r.id for r in RecordingRepository(c).list_for_session(session_id)]
            if not SessionRepository(c).delete(session_id):
                raise NotFound(f"session {session_id} not found")
        for recording_id in recording_ids:
            self._media.delete(recording_id)

    # --- recordings ---------------------------------------------------------

    def add_recording(self, session_id: int, capture: CaptureSettings, original_name: str,
                      content: BinaryIO) -> Recording:
        """Store an upload and queue it for analysis.

        Raises:
            NotFound: unknown session.
            UploadRejected: wrong file type, empty or too large.
        """
        MediaStore.check_upload_name(original_name)  # fail fast, before any row exists
        with self._db.transaction(write=True) as c:
            _found(SessionRepository(c).get(session_id), "session", session_id)
            recording = RecordingRepository(c).add(session_id, capture, original_name[:255])
        try:
            self._media.save_upload(recording.id, content, original_name)
        except BaseException:
            with self._db.transaction(write=True) as c:
                RecordingRepository(c).delete(recording.id)
            self._media.delete(recording.id)
            raise
        self._submit(recording.id)
        return recording

    def recording_detail(self, recording_id: int) -> RecordingDetail:
        with self._db.transaction() as c:
            recording = _found(RecordingRepository(c).get(recording_id), "recording", recording_id)
            swings = tuple(SwingRepository(c).list_for_recording(recording_id))
        return RecordingDetail(recording, swings, self._progress.get(recording_id))

    def reanalyze(self, recording_id: int, view: CameraView | _KeepView | None = KEEP_VIEW,
                  real_fps: float | _KeepView | None = KEEP_VIEW) -> None:
        """Queue a failed or analyzed recording again, optionally changing the camera view or the
        real-time frame rate (None = detect either automatically). Raises NotReady while it's
        queued or running."""
        with self._db.transaction(write=True) as c:
            repo = RecordingRepository(c)
            _found(repo.get(recording_id), "recording", recording_id)
            if not repo.requeue(recording_id):
                raise NotReady("this recording is already waiting or being analyzed")
            if not isinstance(view, _KeepView):
                repo.set_camera_view(recording_id, view)
            if not isinstance(real_fps, _KeepView):
                repo.set_real_fps(recording_id, real_fps)
        self._submit(recording_id)

    def delete_recording(self, recording_id: int) -> None:
        with self._db.transaction(write=True) as c:
            if not RecordingRepository(c).delete(recording_id):
                raise NotFound(f"recording {recording_id} not found")
        self._media.delete(recording_id)

    def video_file(self, recording_id: int):
        """Path of the playable MP4. Raises NotReady before analysis has produced it."""
        self.recording_detail(recording_id)  # 404 for unknown ids
        path = self._media.video_path(recording_id)
        if not path.is_file():
            raise NotReady("the video is still being prepared")
        return path

    def pose(self, recording_id: int) -> tuple[Recording, PoseTrack]:
        """The cleaned track (what analysis used), at the video file's own fps."""
        detail = self.recording_detail(recording_id)
        try:
            track = self._media.load_track(recording_id)
        except FileNotFoundError:
            raise NotReady("pose data isn't available yet") from None
        return detail.recording, clean(track)

    # --- swings -------------------------------------------------------------

    def swing_detail(self, swing_id: int) -> SwingDetail:
        with self._db.transaction() as c:
            swings = SwingRepository(c)
            swing = _found(swings.get(swing_id), "swing", swing_id)
            recordings = RecordingRepository(c)
            recording = recordings.get(swing.recording_id)
            owner = recordings.owner(swing.recording_id)
            assert recording is not None and owner is not None
            siblings = tuple(s.id for s in swings.list_for_recording(swing.recording_id))
            phases = swings.phases(swing_id)
            metrics = tuple(swings.metrics(swing_id))
        session, profile = owner
        findings, report = self._diagnose(swing, recording, session, profile, metrics)
        return SwingDetail(swing, recording, session, profile, phases, metrics, siblings, findings, report)

    @staticmethod
    def _diagnose(swing: Swing, recording: Recording, session: Session, profile: Profile,
                  metrics: tuple[MetricValue, ...]) -> tuple[tuple[FaultFinding, ...], CoachingReport]:
        """Faults and coaching are derived from stored metrics on every read, so they always
        reflect the current rules and the latest shot-outcome tag."""
        module = module_for(session.sport)
        view = recording.capture.camera_view
        assert view is not None  # analyzed recordings always have a view
        by_key = {m.key: m for m in metrics}
        coach = RuleCoach(module.fault_definitions(), module.metric_definitions(), module.drill_library())
        findings = detect_faults(module.fault_definitions(), by_key, view)
        report = coach.report(CoachingInput(
            findings=findings, metrics=by_key, outcome=swing.shot_outcome,
            fps=recording.effective_fps or 0.0, height_known=profile.draft.height_cm is not None,
            phase_confidence=swing.phase_confidence, view_label=view.label,
            view_detected=recording.view_detected,
            slowmo_factor=recording.slowmo_factor if recording.capture.fps_override is None else 1.0,
        ))
        return tuple(coach.rank(findings, swing.shot_outcome)), report

    def history(self, profile_id: int, exclude_swing_id: int | None = None, limit: int = 12) -> list[SwingDetail]:
        """A golfer's most recent swings (newest first), each with its derived diagnosis."""
        with self._db.transaction() as c:
            ids = SwingRepository(c).recent_for_profile(profile_id, limit, exclude_swing_id)
        return [self.swing_detail(i) for i in ids]

    def update_swing_notes(self, swing_id: int, outcome: ShotOutcome | None, feel_note: str | None) -> Swing:
        with self._db.transaction(write=True) as c:
            swings = SwingRepository(c)
            if not swings.update_notes(swing_id, outcome, feel_note):
                raise NotFound(f"swing {swing_id} not found")
            swing = swings.get(swing_id)
            assert swing is not None
            return swing


def _found[T](value: T | None, kind: str, key: int) -> T:
    if value is None:
        raise NotFound(f"{kind} {key} not found")
    return value
