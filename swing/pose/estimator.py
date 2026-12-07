"""Pose estimation seam: anything that turns a video into a PoseTrack."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Protocol

import numpy as np

from swing.domain.pose import FrameSize, PoseTrack

ProgressCallback = Callable[[float], None]
"""Called with the fraction of frames processed, in [0, 1]."""


class VideoSource(Protocol):
    @property
    def fps(self) -> float: ...

    @property
    def frame_size(self) -> FrameSize: ...

    @property
    def frame_count_hint(self) -> int: ...

    def frames(self) -> Iterator[np.ndarray]:
        """RGB uint8 frames in order."""
        ...


class PoseEstimator(Protocol):
    def estimate(self, video: VideoSource, progress: ProgressCallback | None = None) -> PoseTrack:
        """Track the main person through every frame.

        Postcondition: the track has one entry per decoded frame, with the
        video's fps and frame size. Frames with no person are NaN / 0.
        """
        ...
