"""Scripted pose tracks with known swing timing, for deterministic tests.

The golfer is a stick figure whose hands travel a circular arc around the
shoulders: address (hands below) -> top (hands overhead) -> impact (back at
address) -> finish (overhead on the other side). We know exactly when each
of those happens, so tests can check detection against ground truth.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from swing.domain.body import JOINT_COUNT, Joint
from swing.domain.pose import FrameSize, PoseTrack
from swing.domain.records import CameraView

SIZE = FrameSize(720, 1280)
CX = 360.0
SHIN_PX = 150.0


@dataclass(frozen=True)
class SwingScript:
    address_s: float = 1.0      # still at address before the takeaway
    backswing_s: float = 0.8
    pause_s: float = 0.0        # hands held still at the top before the downswing
    downswing_s: float = 0.3
    follow_s: float = 0.4
    finish_s: float = 1.0       # still in the finish

    @property
    def duration_s(self) -> float:
        return self.address_s + self.backswing_s + self.pause_s + self.downswing_s + self.follow_s + self.finish_s

    @property
    def top_s(self) -> float:
        return self.address_s + self.backswing_s

    @property
    def impact_s(self) -> float:
        return self.top_s + self.pause_s + self.downswing_s


@dataclass(frozen=True)
class Golfer:
    """Body layout and scripted movements. Positions in pixels, y down."""

    view: CameraView = CameraView.FACE_ON
    # Movements applied linearly between address and impact (pixels):
    head_drop_at_impact: float = 0.0      # + = head moves down
    pelvis_toward_target_at_impact: float = 0.0
    scripts: tuple[SwingScript, ...] = field(default_factory=lambda: (SwingScript(),))
    gap_s: float = 0.0                     # still time between swings


def _arc_angle(t: float, s: SwingScript) -> float:
    """Hand angle around the shoulders in degrees: 0 = address, 180 = top, -180 = finish."""
    if t < s.address_s:
        return 0.0
    t -= s.address_s
    if t < s.backswing_s:
        u = t / s.backswing_s
        return 180.0 * (1 - np.cos(np.pi * u)) / 2  # eases in and out
    t -= s.backswing_s
    if t < s.pause_s:
        return 180.0
    t -= s.pause_s
    if t < s.downswing_s:
        u = t / s.downswing_s
        return 180.0 * (1 - u**2)  # accelerates into impact
    t -= s.downswing_s
    if t < s.follow_s:
        u = t / s.follow_s
        return -180.0 * (1 - (1 - u) ** 2)  # decelerates after impact
    return -180.0


def _downswing_progress(t: float, s: SwingScript) -> float:
    """0 until the top, 1 from impact on: drives the scripted head/pelvis moves."""
    return float(np.clip((t - s.top_s - s.pause_s) / s.downswing_s, 0.0, 1.0))


def golfer_track(golfer: Golfer = Golfer(), fps: float = 120.0, drift_px_per_s: float = 0.0) -> PoseTrack:
    """A right-handed golfer. Face-on the target is image-right (+x);
    down the line the golfer faces image-right (toward the ball)."""
    face_on = golfer.view is CameraView.FACE_ON
    starts = []
    clock = 0.0
    for script in golfer.scripts:
        starts.append(clock)
        clock += script.duration_s + golfer.gap_s
    frames = round(clock * fps)
    xy = np.zeros((frames, JOINT_COUNT, 2))
    for i in range(frames):
        t = i / fps
        k = max(j for j, start in enumerate(starts) if start <= t)
        script, local = golfer.scripts[k], t - starts[k]
        angle = _arc_angle(local, script)
        if local > script.duration_s:
            # Between swings: walk the club slowly back down to address.
            angle *= 1 - (local - script.duration_s) / golfer.gap_s
        xy[i] = _pose(golfer, face_on, angle, _downswing_progress(local, script))
        xy[i, :, 0] += drift_px_per_s * t  # handheld camera panning
    return PoseTrack(xy, np.full((frames, JOINT_COUNT), 0.95), fps, SIZE)


def still_track(seconds: float = 4.0, fps: float = 60.0, view: CameraView = CameraView.FACE_ON) -> PoseTrack:
    """A golfer standing at address who never swings."""
    pose = _pose(Golfer(view=view), view is CameraView.FACE_ON, 0.0, 0.0)
    frames = int(seconds * fps)
    return PoseTrack(np.repeat(pose[None], frames, axis=0), np.full((frames, JOINT_COUNT), 0.95), fps, SIZE)


def _pose(golfer: Golfer, face_on: bool, angle_deg: float, downswing_progress: float) -> np.ndarray:
    p = np.zeros((JOINT_COUNT, 2))
    # Face-on the body is seen at full width; down the line it's edge-on.
    width = 1.0 if face_on else 0.12
    shift = golfer.pelvis_toward_target_at_impact * downswing_progress
    drop = golfer.head_drop_at_impact * downswing_progress
    lean = 0.0 if face_on else 120.0  # DTL: shoulders ahead of hips (bent toward ball)

    def put(joint: Joint, x: float, y: float) -> None:
        p[joint.value] = (x, y)

    # Lead side (golfer's left) is image-right face-on.
    for side, sign in (("LEFT", 1.0), ("RIGHT", -1.0)):
        put(Joint[f"{side}_ANKLE"], CX + sign * 60 * width, 1100)
        put(Joint[f"{side}_HEEL"], CX + sign * 60 * width - (0 if face_on else 30), 1115)
        put(Joint[f"{side}_FOOT_INDEX"], CX + sign * 60 * width + (0 if face_on else 30), 1120)
        put(Joint[f"{side}_KNEE"], CX + sign * 50 * width, 1100 - SHIN_PX)
        put(Joint[f"{side}_HIP"], CX + sign * 45 * width + shift, 800)
        put(Joint[f"{side}_SHOULDER"], CX + sign * 70 * width + lean + shift, 560)
        put(Joint[f"{side}_EAR"], CX + sign * 25 * width + lean + shift, 470 + drop)
    put(Joint.NOSE, CX + lean + shift + (0 if face_on else 25), 475 + drop)

    # Hands on an arc of radius 300 around the shoulder centre. Backswing
    # goes toward the trail side (image-left face-on, away from ball DTL).
    centre = np.array([CX + lean + shift, 560.0])
    theta = np.radians(angle_deg)
    hands = centre + 300 * np.array([-np.sin(theta), np.cos(theta)])
    for side, sign in (("LEFT", 1.0), ("RIGHT", -1.0)):
        wrist = hands + np.array([sign * 6, 0])
        shoulder = p[Joint[f"{side}_SHOULDER"].value]
        p[Joint[f"{side}_WRIST"].value] = wrist
        p[Joint[f"{side}_ELBOW"].value] = (shoulder + wrist) / 2
        for finger in ("PINKY", "INDEX", "THUMB"):
            p[Joint[f"{side}_{finger}"].value] = wrist
    for name in ("LEFT_EYE_INNER", "LEFT_EYE", "LEFT_EYE_OUTER", "RIGHT_EYE_INNER", "RIGHT_EYE",
                 "RIGHT_EYE_OUTER", "MOUTH_LEFT", "MOUTH_RIGHT"):
        p[Joint[name].value] = p[Joint.NOSE.value]
    return p


def mirrored(track: PoseTrack) -> PoseTrack:
    """The same motion as a left-handed golfer would produce it.

    Flip the image horizontally *and* swap left/right labels: a mirrored
    person's anatomical left ends up where their right was.
    """
    xy = np.array(track.positions)
    xy[:, :, 0] = track.frame_size.width - xy[:, :, 0]
    order = np.arange(JOINT_COUNT)
    for joint in Joint:
        if joint.name.startswith("LEFT_"):
            twin = Joint[joint.name.replace("LEFT_", "RIGHT_", 1)]
            order[joint.value], order[twin.value] = twin.value, joint.value
    return PoseTrack(xy[:, order], np.array(track.visibilities)[:, order], track.fps, track.frame_size)
