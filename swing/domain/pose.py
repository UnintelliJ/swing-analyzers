"""PoseTrack: one person's joint positions over every frame of a video."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from swing.domain.body import JOINT_COUNT, Joint


@dataclass(frozen=True)
class FrameSize:
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"frame size must be positive, got {self.width}x{self.height}")


class PoseTrack:
    """Per-frame 2D joint positions, in pixels of the analyzed video.

    x grows to the right and y grows *down* (image convention). Frames where
    the model found nobody hold NaN positions and 0 visibility.

    Immutable: the arrays are copied in and exposed read-only, so a caller
    can't change a track that other code is already holding.
    """

    __slots__ = ("_fps", "_frame_size", "_visibility", "_xy")

    def __init__(
        self,
        xy: np.ndarray,
        visibility: np.ndarray,
        fps: float,
        frame_size: FrameSize,
    ) -> None:
        """Create a track.

        Args:
            xy: (frames, 33, 2) pixel positions; NaN where undetected.
            visibility: (frames, 33) scores in [0, 1].
            fps: frames per second of real time (after any slow-mo correction).
            frame_size: size of the frames the positions refer to.

        Raises:
            ValueError: on shape mismatch, an empty track, or fps <= 0.
        """
        xy = np.array(xy, dtype=np.float32)  # copy: never alias the caller's array
        visibility = np.array(visibility, dtype=np.float32)
        if xy.ndim != 3 or xy.shape[1:] != (JOINT_COUNT, 2):
            raise ValueError(f"xy must have shape (frames, {JOINT_COUNT}, 2), got {xy.shape}")
        if visibility.shape != xy.shape[:2]:
            raise ValueError(f"visibility shape {visibility.shape} does not match xy {xy.shape[:2]}")
        if xy.shape[0] == 0:
            raise ValueError("a track needs at least one frame")
        if not fps > 0:
            raise ValueError(f"fps must be positive, got {fps}")
        visibility = np.clip(np.nan_to_num(visibility, nan=0.0), 0.0, 1.0)
        xy.setflags(write=False)
        visibility.setflags(write=False)
        self._xy = xy
        self._visibility = visibility
        self._fps = float(fps)
        self._frame_size = frame_size

    @property
    def frame_count(self) -> int:
        return int(self._xy.shape[0])

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def frame_size(self) -> FrameSize:
        return self._frame_size

    @property
    def duration_s(self) -> float:
        return self.frame_count / self._fps

    @property
    def positions(self) -> np.ndarray:
        """All positions, (frames, joints, 2). Read-only."""
        return self._xy

    @property
    def visibilities(self) -> np.ndarray:
        """All visibility scores, (frames, joints). Read-only."""
        return self._visibility

    def xy(self, joint: Joint) -> np.ndarray:
        """Positions of one joint over time, (frames, 2). Read-only view."""
        return self._xy[:, joint.value, :]

    def visibility(self, joint: Joint) -> np.ndarray:
        """Visibility of one joint over time, (frames,). Read-only view."""
        return self._visibility[:, joint.value]

    def frames_to_seconds(self, frames: float) -> float:
        return frames / self._fps

    def seconds_to_frames(self, seconds: float) -> int:
        return round(seconds * self._fps)

    def with_data(self, xy: np.ndarray, visibility: np.ndarray | None = None) -> PoseTrack:
        """A new track with replaced positions (and optionally visibility)."""
        return PoseTrack(
            xy,
            self._visibility if visibility is None else visibility,
            self._fps,
            self._frame_size,
        )

    def with_fps(self, fps: float) -> PoseTrack:
        """Same frames, different time base (used for slow-mo correction)."""
        return PoseTrack(self._xy, self._visibility, fps, self._frame_size)
