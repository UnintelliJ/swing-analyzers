"""Per-frame body signals for golf, computed once per track.

Positions are anchored to the lead foot: every point is expressed relative
to where the lead foot is in that frame. The lead foot stays planted from
address through impact, so this cancels handheld-camera drift, which would
otherwise show up as fake head or hip movement.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np

from swing.analysis.geometry import gaussian_smooth_1d, gaussian_smooth_points, nanmean_points, speed
from swing.domain.body import BodyPart, Handedness, Joint, Role
from swing.domain.pose import PoseTrack
from swing.sports.base import AnalysisError

_MIN_VISIBLE = 0.5
_MIN_SHIN_FRAMES = 5
_TORSO = (Joint.LEFT_SHOULDER, Joint.RIGHT_SHOULDER, Joint.LEFT_HIP, Joint.RIGHT_HIP)
# Shin (knee to ankle) / torso (mid-shoulder to mid-hip) for an average adult.
_SHIN_PER_TORSO = 0.85
_ANCHOR_SIGMA_S = 0.15
_SPEED_SIGMA_S = 0.03


@dataclass(frozen=True)
class SwingWindow:
    """Frames that contain one swing; `peak` is its fastest hand movement."""

    start: int
    peak: int
    end: int  # exclusive

    def __post_init__(self) -> None:
        if not 0 <= self.start <= self.peak < self.end:
            raise ValueError(f"bad window {self}")


class GolfSignals:
    """Derived signals. Arrays are read-only; build with from_track()."""

    def __init__(self, track: PoseTrack, handedness: Handedness, shin_px: float, anchor: np.ndarray) -> None:
        self.track = track
        self.handedness = handedness
        self.fps = track.fps
        self.shin_px = shin_px
        self.anchor = _frozen(anchor)

        def joint(part: BodyPart, role: Role) -> Joint:
            return handedness.joint(part, role)

        self.lead_wrist = self.point(joint(BodyPart.WRIST, Role.LEAD))
        self.trail_wrist = self.point(joint(BodyPart.WRIST, Role.TRAIL))
        self.hands = _frozen(nanmean_points(track, Joint.LEFT_WRIST, Joint.RIGHT_WRIST) - anchor)
        raw_speed = speed(self.hands, track.fps) / shin_px
        self.hand_speed = _frozen(gaussian_smooth_1d(raw_speed, _SPEED_SIGMA_S * track.fps))
        shoulders = nanmean_points(track, Joint.LEFT_SHOULDER, Joint.RIGHT_SHOULDER)
        self.shoulders_y = _frozen(shoulders[:, 1] - anchor[:, 1])
        self.hips_y = _frozen(nanmean_points(track, Joint.LEFT_HIP, Joint.RIGHT_HIP)[:, 1] - anchor[:, 1])
        self.lead_shoulder_y = _frozen(self.point(joint(BodyPart.SHOULDER, Role.LEAD))[:, 1])
        self.trail_shoulder_y = _frozen(self.point(joint(BodyPart.SHOULDER, Role.TRAIL))[:, 1])
        self.wrist_visibility = _frozen(
            (track.visibility(Joint.LEFT_WRIST) + track.visibility(Joint.RIGHT_WRIST)) / 2
        )

    @classmethod
    def from_track(cls, track: PoseTrack, handedness: Handedness) -> GolfSignals:
        """Raises AnalysisError if the legs and torso are never clearly visible."""
        shin_px = measure_shin_px(track)
        if shin_px is None:
            raise AnalysisError(
                "Couldn't see the golfer's legs and torso clearly. Film with the whole body in frame."
            )
        return cls(track, handedness, shin_px, lead_foot_anchor(track, handedness))

    @property
    def frame_count(self) -> int:
        return self.track.frame_count

    def point(self, joint: Joint) -> np.ndarray:
        """A joint's anchored position over time, (frames, 2)."""
        return _frozen(self.track.xy(joint) - self.anchor)

    def mid(self, *joints: Joint) -> np.ndarray:
        """Anchored mean of several joints over time, (frames, 2)."""
        return _frozen(nanmean_points(self.track, *joints) - self.anchor)


def measure_shin_px(track: PoseTrack) -> float | None:
    """Typical knee-to-ankle length in pixels, or None if never visible.

    The shin is the body's most reliable ruler here: it's nearly vertical
    in both camera views, so it isn't foreshortened like the torso is
    face-on. Falls back to torso length when the shins can't be seen.
    """
    lengths = []
    for knee, ankle in ((Joint.LEFT_KNEE, Joint.LEFT_ANKLE), (Joint.RIGHT_KNEE, Joint.RIGHT_ANKLE)):
        visible = (track.visibility(knee) > _MIN_VISIBLE) & (track.visibility(ankle) > _MIN_VISIBLE)
        length = np.linalg.norm(track.xy(knee) - track.xy(ankle), axis=1)
        lengths.append(np.where(visible, length, np.nan))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)  # frames with neither shin
        per_frame = np.nanmean(np.stack(lengths), axis=0)
    per_frame = per_frame[~np.isnan(per_frame)]
    if per_frame.size >= _MIN_SHIN_FRAMES:
        return float(np.median(per_frame))

    torso_visible = np.all(track.visibilities[:, [j.value for j in _TORSO]] > _MIN_VISIBLE, axis=1)
    torso = np.linalg.norm(
        nanmean_points(track, Joint.LEFT_SHOULDER, Joint.RIGHT_SHOULDER)
        - nanmean_points(track, Joint.LEFT_HIP, Joint.RIGHT_HIP),
        axis=1,
    )[torso_visible]
    if torso.size >= _MIN_SHIN_FRAMES:
        return float(np.median(torso)) * _SHIN_PER_TORSO
    return None


def lead_foot_anchor(track: PoseTrack, handedness: Handedness) -> np.ndarray:
    """Smoothed lead-foot position per frame, (frames, 2); zeros if never seen."""
    lead = Role.LEAD
    foot = nanmean_points(
        track,
        handedness.joint(BodyPart.ANKLE, lead),
        handedness.joint(BodyPart.HEEL, lead),
        handedness.joint(BodyPart.FOOT_INDEX, lead),
    )
    if np.all(np.isnan(foot[:, 0])):
        foot = nanmean_points(track, Joint.LEFT_ANKLE, Joint.RIGHT_ANKLE)
    if np.all(np.isnan(foot[:, 0])):
        return np.zeros((track.frame_count, 2))
    smoothed = gaussian_smooth_points(foot, _ANCHOR_SIGMA_S * track.fps)
    return np.stack([_interpolate_nans(smoothed[:, k]) for k in range(2)], axis=1)


def _interpolate_nans(values: np.ndarray) -> np.ndarray:
    valid = ~np.isnan(values)
    if valid.all():
        return values
    index = np.arange(values.size)
    return np.interp(index, index[valid], values[valid])


def _frozen(array: np.ndarray) -> np.ndarray:
    array = np.array(array, dtype=np.float64)
    array.setflags(write=False)
    return array
