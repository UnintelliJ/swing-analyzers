"""Drawing analysis overlays onto video frames (BGR numpy images).

Mirrors the browser viewer (web/src/components/SwingViewer.tsx) so key
frames sent to Claude and teach tapes look like what the golfer saw in the
app: lead side green, trail side blue, hand path blue then orange, guides
yellow, focus rings amber.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from swing.domain.body import SKELETON_EDGES, BodyPart, Handedness, Joint, Role
from swing.domain.diagnosis import Guide


def _bgr(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return (b, g, r)


LEAD = _bgr("#4ade80")
TRAIL = _bgr("#38bdf8")
CENTRE = _bgr("#f8fafc")
BACKSWING = _bgr("#60a5fa")
DOWNSWING = _bgr("#fb923c")
FOLLOW = _bgr("#e2e8f0")
GUIDE = _bgr("#facc15")
FOCUS = _bgr("#fbbf24")
MARKER = _bgr("#f43f5e")
GHOST = _bgr("#ffffff")


@dataclass(frozen=True)
class FramePose:
    """One frame's joints: (33, 2) pixel positions (NaN = missing) and (33,) visibility."""

    xy: np.ndarray
    visibility: np.ndarray

    def point(self, joint: Joint) -> np.ndarray | None:
        p = self.xy[joint.value]
        return None if np.isnan(p[0]) else p

    def mean(self, *joints: Joint) -> np.ndarray | None:
        points = [p for p in (self.point(j) for j in joints) if p is not None]
        return np.mean(points, axis=0) if points else None


def line_scale(image: np.ndarray) -> float:
    """Line widths that look the same at any resolution."""
    return image.shape[0] / 900.0


def _pt(p: np.ndarray) -> tuple[int, int]:
    return round(float(p[0])), round(float(p[1]))


def draw_skeleton(image: np.ndarray, pose: FramePose, handedness: Handedness, alpha: float = 1.0) -> None:
    """Bones coloured by side; dims joints the model wasn't sure about."""
    s = line_scale(image)
    lead_side = handedness.side_of(Role.LEAD).name
    layer = image.copy() if alpha < 1.0 else image
    for a, b in SKELETON_EDGES:
        pa, pb = pose.point(a), pose.point(b)
        if pa is None or pb is None:
            continue
        sides = {a.name.split("_")[0], b.name.split("_")[0]}
        if sides == {lead_side}:
            color = LEAD
        elif len(sides) == 1 and sides <= {"LEFT", "RIGHT"}:
            color = TRAIL
        else:
            color = CENTRE
        cv2.line(layer, _pt(pa), _pt(pb), color, max(1, int(3.5 * s)), cv2.LINE_AA)
    for joint in Joint:
        if joint.value < 11 and joint is not Joint.NOSE:
            continue
        p = pose.point(joint)
        if p is not None:
            cv2.circle(layer, _pt(p), max(2, int(4.5 * s)), CENTRE, -1, cv2.LINE_AA)
    if layer is not image:
        cv2.addWeighted(layer, alpha, image, 1 - alpha, 0, dst=image)


def draw_hand_path(image: np.ndarray, hands: np.ndarray, start: int, upto: int,
                   top: int | None, impact: int | None) -> None:
    """Wrist-midpoint trail from `start` to `upto` (inclusive), coloured by swing segment.

    `hands` is (frames, 2) indexed from the same origin as start/upto.
    """
    s = line_scale(image)
    previous = None
    for f in range(max(0, start), min(upto, len(hands) - 1) + 1):
        p = hands[f]
        if np.isnan(p[0]):
            continue
        if previous is not None:
            color = BACKSWING if top is None or f <= top else DOWNSWING if impact is None or f <= impact else FOLLOW
            cv2.line(image, _pt(previous), _pt(p), color, max(1, int(3 * s)), cv2.LINE_AA)
        previous = p


def draw_focus(image: np.ndarray, pose: FramePose, joints: tuple[Joint, ...]) -> None:
    """Amber rings around the joints a fault is about."""
    s = line_scale(image)
    for joint in joints:
        p = pose.point(joint)
        if p is not None:
            cv2.circle(image, _pt(p), int(16 * s), FOCUS, max(2, int(3 * s)), cv2.LINE_AA)


def draw_marker(image: np.ndarray, x: float, y: float, number: int | None = None) -> None:
    """A target marker at normalized (x, y) in [0, 1] (Claude's observation points)."""
    s = line_scale(image)
    h, w = image.shape[:2]
    centre = (int(x * w), int(y * h))
    cv2.circle(image, centre, int(26 * s), MARKER, max(2, int(4 * s)), cv2.LINE_AA)
    cv2.circle(image, centre, int(5 * s), MARKER, -1, cv2.LINE_AA)
    if number is not None:
        cv2.putText(image, str(number), (centre[0] + int(30 * s), centre[1] - int(20 * s)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.1 * s, MARKER, max(2, int(3 * s)), cv2.LINE_AA)


def _dashed(image: np.ndarray, a: np.ndarray, b: np.ndarray, color: tuple[int, int, int], width: int,
            dash: float) -> None:
    length = float(np.hypot(*(b - a)))
    if length < 1:
        return
    steps = int(length // (2 * dash)) + 1
    for i in range(steps):
        t0, t1 = (2 * i * dash) / length, min(((2 * i + 1) * dash) / length, 1.0)
        if t0 >= 1:
            break
        cv2.line(image, _pt(a + (b - a) * t0), _pt(a + (b - a) * t1), color, width, cv2.LINE_AA)


def draw_guides(image: np.ndarray, guides: frozenset[Guide], address: FramePose, p2: FramePose | None,
                shift: np.ndarray, handedness: Handedness) -> None:
    """Reference lines taken from the address pose, moved by `shift` (lead-foot drift)."""
    if not guides:
        return
    s = line_scale(image)
    width, dash = max(2, int(2.5 * s)), 10 * s

    def at(p: np.ndarray) -> np.ndarray:
        return p + shift

    head = address.mean(Joint.NOSE, Joint.LEFT_EAR, Joint.RIGHT_EAR)
    shoulders = address.mean(Joint.LEFT_SHOULDER, Joint.RIGHT_SHOULDER)
    hips = address.mean(Joint.LEFT_HIP, Joint.RIGHT_HIP)
    knees = address.mean(Joint.LEFT_KNEE, Joint.RIGHT_KNEE)
    ankles = address.mean(Joint.LEFT_ANKLE, Joint.RIGHT_ANKLE)
    shin = float(np.hypot(*(knees - ankles))) if knees is not None and ankles is not None else 120 * s

    if Guide.HEAD_BOX in guides and head is not None:
        c = at(head)
        cv2.circle(image, _pt(c), int(0.32 * shin), GUIDE, width, cv2.LINE_AA)
    if Guide.HEAD_LINE in guides and head is not None and shoulders is not None:
        _dashed(image, at(np.array([head[0], head[1] - 0.7 * shin])),
                at(np.array([head[0], shoulders[1] + 0.3 * shin])), GUIDE, width, dash)
    if Guide.HIP_LINES in guides and shoulders is not None and ankles is not None:
        for role in (Role.LEAD, Role.TRAIL):
            hip = address.point(handedness.joint(BodyPart.HIP, role))
            if hip is not None:
                _dashed(image, at(np.array([hip[0], shoulders[1]])), at(np.array([hip[0], ankles[1]])),
                        GUIDE, width, dash)
    if Guide.SPINE_LINE in guides and hips is not None and shoulders is not None:
        d = shoulders - hips
        _dashed(image, at(hips - 0.25 * d), at(shoulders + 0.6 * d), GUIDE, width, dash)
    if Guide.BUTT_LINE in guides and hips is not None and shoulders is not None and knees is not None:
        toes = address.mean(Joint.LEFT_FOOT_INDEX, Joint.RIGHT_FOOT_INDEX)
        heels = address.mean(Joint.LEFT_HEEL, Joint.RIGHT_HEEL)
        feet_known = toes is not None and heels is not None and toes[0] != heels[0]
        toward_ball = np.sign(toes[0] - heels[0]) if feet_known else 1
        x = hips[0] - toward_ball * 0.35 * shin
        _dashed(image, at(np.array([x, shoulders[1]])), at(np.array([x, knees[1]])), GUIDE, width, dash)
    if Guide.HAND_CHECKPOINT in guides and p2 is not None:
        hands = p2.mean(Joint.LEFT_WRIST, Joint.RIGHT_WRIST)
        if hands is not None:
            cv2.circle(image, _pt(at(hands)), int(0.22 * shin), GUIDE, width, cv2.LINE_AA)


def lead_foot_shift(handedness: Handedness, address: FramePose, current: FramePose) -> np.ndarray:
    """How far the lead foot moved between two frames (cancels camera drift for guides)."""
    joints = tuple(handedness.joint(p, Role.LEAD) for p in (BodyPart.ANKLE, BodyPart.HEEL, BodyPart.FOOT_INDEX))
    a, b = address.mean(*joints), current.mean(*joints)
    return b - a if a is not None and b is not None else np.zeros(2)
