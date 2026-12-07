"""MediaPipe Pose Landmarker adapter."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from swing.domain.body import JOINT_COUNT
from swing.domain.pose import PoseTrack
from swing.pose.estimator import ProgressCallback, VideoSource

_PROGRESS_EVERY = 15  # frames between progress callbacks


class MediaPipeEstimator:
    """PoseEstimator backed by MediaPipe's Pose Landmarker (33 joints).

    Not thread-safe: use one instance per worker thread. A fresh landmarker
    is created per video so tracking state never leaks between clips.
    """

    def __init__(self, model_path: Path, min_confidence: float = 0.5) -> None:
        """Raises FileNotFoundError if the model file is missing."""
        if not model_path.is_file():
            raise FileNotFoundError(
                f"pose model not found at {model_path}; run `uv run swing fetch-model`"
            )
        self._model_path = model_path
        self._min_confidence = min_confidence

    def estimate(self, video: VideoSource, progress: ProgressCallback | None = None) -> PoseTrack:
        # Imported here so the rest of the app (and the tests) don't pay
        # MediaPipe's import cost or need its native library.
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python.vision import (
            PoseLandmarker,
            PoseLandmarkerOptions,
            RunningMode,
        )

        options = PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(self._model_path)),
            running_mode=RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=self._min_confidence,
            min_pose_presence_confidence=self._min_confidence,
            min_tracking_confidence=self._min_confidence,
        )
        width, height = video.frame_size.width, video.frame_size.height
        total = max(video.frame_count_hint, 1)
        positions: list[np.ndarray] = []
        visibilities: list[np.ndarray] = []
        last_timestamp_ms = -1
        with PoseLandmarker.create_from_options(options) as landmarker:
            for index, frame in enumerate(video.frames()):
                # VIDEO mode needs strictly increasing timestamps in ms.
                timestamp_ms = max(int(index * 1000.0 / video.fps), last_timestamp_ms + 1)
                last_timestamp_ms = timestamp_ms
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(frame))
                result = landmarker.detect_for_video(image, timestamp_ms)
                xy = np.full((JOINT_COUNT, 2), np.nan, dtype=np.float32)
                vis = np.zeros(JOINT_COUNT, dtype=np.float32)
                if result.pose_landmarks:
                    for j, landmark in enumerate(result.pose_landmarks[0][:JOINT_COUNT]):
                        xy[j] = (landmark.x * width, landmark.y * height)
                        vis[j] = landmark.visibility if landmark.visibility is not None else 0.0
                positions.append(xy)
                visibilities.append(vis)
                if progress and index % _PROGRESS_EVERY == 0:
                    progress(min(index / total, 1.0))
        if not positions:
            raise ValueError("the video has no frames")
        vis_array = np.stack(visibilities)
        # Some model builds report visibility as a logit instead of a probability.
        if vis_array.size and (vis_array.min() < 0 or vis_array.max() > 1):
            vis_array = 1.0 / (1.0 + np.exp(-vis_array))
        if progress:
            progress(1.0)
        return PoseTrack(np.stack(positions), vis_array, video.fps, video.frame_size)
