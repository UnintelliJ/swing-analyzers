"""Running the full pipeline for one recording."""

from __future__ import annotations

import logging
from collections.abc import Callable

from swing.analysis.time_scale import analyze_with_time_scale
from swing.domain.records import VideoInfo
from swing.pose.estimator import PoseEstimator, ProgressCallback
from swing.pose.smoothing import clean
from swing.pose.video import OpenCvVideo, VideoError, normalize_video
from swing.sports.base import AnalysisError, AthleteContext
from swing.sports.registry import module_for
from swing.storage.db import Database
from swing.storage.media import MediaStore
from swing.storage.repositories import RecordingRepository

log = logging.getLogger(__name__)

# Normalizing the video is quick; pose estimation is most of the work.
_NORMALIZE_SHARE = 0.1


class RecordingAnalyzer:
    """upload -> playable video -> pose track -> swings, phases, metrics -> database.

    Not thread-safe (the estimator isn't): one instance per worker thread.
    """

    def __init__(self, db: Database, media: MediaStore, estimator: PoseEstimator,
                 on_progress: Callable[[int, float], None] | None = None) -> None:
        self._db = db
        self._media = media
        self._estimator = estimator
        self._on_progress = on_progress

    def run(self, recording_id: int) -> None:
        """Analyze one recording if it's pending. Never raises for bad videos:
        failures are recorded on the recording for the user to see."""
        with self._db.transaction(write=True) as connection:
            repo = RecordingRepository(connection)
            if not repo.claim(recording_id):
                return  # deleted, or already handled
            recording = repo.get(recording_id)
            owner = repo.owner(recording_id)
        assert recording is not None and owner is not None
        session, profile = owner

        try:
            self._report(recording_id, 0.0)
            video_path = self._media.video_path(recording_id)
            normalize_video(self._media.upload_path(recording_id), video_path)
            self._report(recording_id, _NORMALIZE_SHARE)

            video = OpenCvVideo(video_path)
            raw = self._estimator.estimate(video, self._pose_progress(recording_id))
            self._media.save_track(recording_id, raw)

            # A detected view is stored on the recording, but re-analysis should detect it again.
            requested_view = None if recording.view_detected else recording.capture.camera_view
            athlete = AthleteContext(profile.handedness, profile.draft.height_cm, requested_view)
            module = module_for(session.sport)
            fps_override = recording.capture.fps_override
            if fps_override:  # the user told us the real frame rate
                analysis, slowmo = module.analyze(clean(raw.with_fps(fps_override)), athlete), 1.0
            else:
                timed = analyze_with_time_scale(module, raw, athlete)
                analysis, slowmo = timed.analysis, timed.slowmo_factor
            info = VideoInfo(video.fps, raw.frame_count, video.frame_size.width, video.frame_size.height)

            with self._db.transaction(write=True) as connection:
                RecordingRepository(connection).save_analysis(recording_id, info, analysis, slowmo)
            log.info("recording %s: %d swing(s), view %s, slow-mo x%g", recording_id, len(analysis.swings),
                     analysis.view.value, slowmo)
        except (AnalysisError, VideoError, FileNotFoundError) as exc:
            self._fail(recording_id, str(exc))
        except Exception as exc:  # unexpected: keep the worker alive, but leave a trace
            log.exception("recording %s failed", recording_id)
            self._fail(recording_id, f"Unexpected error: {type(exc).__name__}: {exc}")
        finally:
            self._report(recording_id, 1.0)

    def _fail(self, recording_id: int, message: str) -> None:
        with self._db.transaction(write=True) as connection:
            RecordingRepository(connection).mark_failed(recording_id, message)

    def _report(self, recording_id: int, fraction: float) -> None:
        if self._on_progress:
            self._on_progress(recording_id, fraction)

    def _pose_progress(self, recording_id: int) -> ProgressCallback:
        def callback(fraction: float) -> None:
            self._report(recording_id, _NORMALIZE_SHARE + (1 - _NORMALIZE_SHARE) * 0.99 * fraction)
        return callback
