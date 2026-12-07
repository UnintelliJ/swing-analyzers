"""Golf metric catalogue and how each metric is computed.

Every metric is a definition (label, unit, views, typical range) plus a
small pure function of a MeasureContext. Typical ranges are heuristics
gathered from common coaching guidance, not validated norms; the UI says so.

Sign conventions are spelled out in each definition's sign_note and are
handedness-independent: "toward target" means toward the target for
right- and left-handed golfers alike.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from swing.analysis.geometry import joint_angle_deg, lean_from_vertical_deg
from swing.domain.body import BodyPart, Joint, Role
from swing.domain.metrics import MetricDefinition, MetricGroup, MetricValue, Range, Unit
from swing.domain.phases import PhaseTimeline
from swing.domain.records import CameraView
from swing.sports.golf.phases import GolfPhase
from swing.sports.golf.signals import GolfSignals

# Knee-to-ankle length as a fraction of standing height (anthropometric
# tables, e.g. Drillis & Contini). Used to turn pixels into centimetres.
SHIN_FRACTION_OF_HEIGHT = 0.246
DEFAULT_HEIGHT_CM = 175.0
# Frame rate at which phase timing is as precise as we need.
FULL_TIMING_FPS = 120.0

P1, P2, P4, P6, P7 = GolfPhase.P1, GolfPhase.P2, GolfPhase.P4, GolfPhase.P6, GolfPhase.P7
ANY = frozenset(CameraView)
FACE_ON = frozenset({CameraView.FACE_ON})
DTL = frozenset({CameraView.DTL})

HEAD = (Joint.NOSE, Joint.LEFT_EAR, Joint.RIGHT_EAR)
PELVIS = (Joint.LEFT_HIP, Joint.RIGHT_HIP)
SHOULDERS = (Joint.LEFT_SHOULDER, Joint.RIGHT_SHOULDER)
HANDS = (Joint.LEFT_WRIST, Joint.RIGHT_WRIST)


@dataclass(frozen=True)
class BodyScale:
    cm_per_px: float
    confidence: float


@dataclass(frozen=True)
class Direction:
    """Which way is 'forward' in the image: +1 = image right, -1 = image left.

    Face-on, forward means toward the target. Down the line, it means
    toward the ball (away from the golfer's back).
    """

    sign: float
    confidence: float


class MeasureContext:
    """Everything a metric function can look at, for one swing."""

    def __init__(
        self,
        signals: GolfSignals,
        timeline: PhaseTimeline[GolfPhase],
        view: CameraView,
        height_cm: float | None,
    ) -> None:
        self.signals = signals
        self.timeline = timeline
        self.view = view
        known_height = height_cm is not None
        shin_cm = SHIN_FRACTION_OF_HEIGHT * (height_cm if known_height else DEFAULT_HEIGHT_CM)
        self.scale = BodyScale(shin_cm / signals.shin_px, 1.0 if known_height else 0.8)
        self.forward = _forward_direction(signals, timeline.frame(P1), view)

    def lead(self, part: BodyPart) -> Joint:
        return self.signals.handedness.joint(part, Role.LEAD)

    def trail(self, part: BodyPart) -> Joint:
        return self.signals.handedness.joint(part, Role.TRAIL)

    def at(self, joints: tuple[Joint, ...], phase: GolfPhase) -> np.ndarray:
        """Anchored mean position of the joints at a phase, shape (2,)."""
        return self.signals.mid(*joints)[self.timeline.frame(phase)]

    def visibility(self, joints: tuple[Joint, ...], *phases: GolfPhase) -> float:
        frames = [self.timeline.frame(p) for p in phases]
        vis = self.signals.track.visibilities[np.ix_(frames, [j.value for j in joints])]
        return float(np.mean(vis))

    def confidence(self, joints: tuple[Joint, ...], *phases: GolfPhase, distance: bool = False,
                   direction: bool = False) -> float:
        value = self.visibility(joints, *phases) * self.timeline.confidence
        if distance:
            value *= self.scale.confidence
        if direction:
            value *= self.forward.confidence
        return float(np.clip(value, 0.0, 1.0))

    def timing_confidence(self) -> float:
        # A frame is 1/fps of uncertainty on a ~300 ms downswing.
        fps_factor = np.clip(np.sqrt(self.signals.fps / FULL_TIMING_FPS), 0.3, 1.0)
        return float(np.clip(fps_factor * self.timeline.confidence, 0.0, 1.0))

    def ms_between(self, start: GolfPhase, end: GolfPhase) -> float:
        frames = self.timeline.frame(end) - self.timeline.frame(start)
        return frames * 1000.0 / self.signals.fps

    def cm(self, pixels: float) -> float:
        return pixels * self.scale.cm_per_px


@dataclass(frozen=True)
class Reading:
    value: float
    confidence: float


Compute = Callable[[MeasureContext], Reading | None]


@dataclass(frozen=True)
class GolfMetric:
    definition: MetricDefinition
    needs: tuple[GolfPhase, ...]
    compute: Compute


# --- metric functions -------------------------------------------------------
# Image y grows downward, so "up" is -dy.


def _backswing_ms(c: MeasureContext) -> Reading:
    return Reading(c.ms_between(P1, P4), c.timing_confidence())


def _downswing_ms(c: MeasureContext) -> Reading:
    return Reading(c.ms_between(P4, P7), c.timing_confidence())


def _tempo_ratio(c: MeasureContext) -> Reading | None:
    down = c.ms_between(P4, P7)
    if down <= 0:
        return None
    return Reading(c.ms_between(P1, P4) / down, c.timing_confidence())


def _rise(joints: tuple[Joint, ...], phase: GolfPhase) -> Compute:
    def compute(c: MeasureContext) -> Reading:
        dy = c.at(joints, phase)[1] - c.at(joints, P1)[1]
        return Reading(c.cm(-dy), c.confidence(joints, P1, phase, distance=True))
    return compute


def _forward_shift(joints: tuple[Joint, ...], start: GolfPhase, end: GolfPhase, sign: float = 1.0) -> Compute:
    """Movement along the view's forward axis between two phases, in cm."""
    def compute(c: MeasureContext) -> Reading:
        dx = c.at(joints, end)[0] - c.at(joints, start)[0]
        value = sign * c.forward.sign * c.cm(dx)
        return Reading(value, c.confidence(joints, start, end, distance=True, direction=True))
    return compute


def _face_on_spine_tilt(phase: GolfPhase) -> Compute:
    def compute(c: MeasureContext) -> Reading:
        # Positive = upper body tilted away from the target.
        angle = lean_from_vertical_deg(c.at(PELVIS, phase), c.at(SHOULDERS, phase), -c.forward.sign)
        return Reading(angle, c.confidence(PELVIS + SHOULDERS, phase, direction=True))
    return compute


def _dtl_spine_angle(c: MeasureContext, phase: GolfPhase) -> float:
    # Positive = bent forward toward the ball.
    return lean_from_vertical_deg(c.at(PELVIS, phase), c.at(SHOULDERS, phase), c.forward.sign)


def _spine_angle_p1(c: MeasureContext) -> Reading:
    return Reading(_dtl_spine_angle(c, P1), c.confidence(PELVIS + SHOULDERS, P1, direction=True))


def _spine_angle_change(phase: GolfPhase) -> Compute:
    def compute(c: MeasureContext) -> Reading:
        change = _dtl_spine_angle(c, phase) - _dtl_spine_angle(c, P1)
        return Reading(change, c.confidence(PELVIS + SHOULDERS, P1, phase, direction=True))
    return compute


def _shoulder_tilt_p7(c: MeasureContext) -> Reading:
    lead = c.at((c.lead(BodyPart.SHOULDER),), P7)
    trail = c.at((c.trail(BodyPart.SHOULDER),), P7)
    # Positive = trail shoulder lower than lead.
    angle = float(np.degrees(np.arctan2(trail[1] - lead[1], abs(trail[0] - lead[0]))))
    return Reading(angle, c.confidence(SHOULDERS, P7))


def _lead_elbow_p4(c: MeasureContext) -> Reading:
    joints = tuple(c.lead(p) for p in (BodyPart.SHOULDER, BodyPart.ELBOW, BodyPart.WRIST))
    points = [c.at((j,), P4) for j in joints]
    # 2D projection of a 3D angle: reads straighter or bentier than reality
    # depending on how the arm points at the camera, so confidence is capped.
    return Reading(joint_angle_deg(*points), 0.7 * c.confidence(joints, P4))


# --- catalogue --------------------------------------------------------------


def _metric(key: str, label: str, unit: Unit, group: MetricGroup, views: frozenset[CameraView],
            description: str, sign_note: str, typical: tuple[float, float] | None,
            needs: tuple[GolfPhase, ...], compute: Compute) -> GolfMetric:
    definition = MetricDefinition(
        key=key, label=label, unit=unit, group=group, views=views, description=description,
        sign_note=sign_note, typical=Range(*typical) if typical else None,
        phases=tuple(p.value for p in needs),
    )
    return GolfMetric(definition, needs, compute)


TOWARD_TARGET = "+ = toward the target"
AWAY_FROM_TARGET = "+ = away from the target"
TOWARD_BALL = "+ = toward the ball"

GOLF_METRICS: tuple[GolfMetric, ...] = (
    _metric("backswing_ms", "Backswing time", Unit.MILLISECONDS, MetricGroup.TEMPO, ANY,
            "Time from the start of the takeaway to the top.", "", (700, 1100), (P1, P4), _backswing_ms),
    _metric("downswing_ms", "Downswing time", Unit.MILLISECONDS, MetricGroup.TEMPO, ANY,
            "Time from the top to impact.", "", (230, 400), (P4, P7), _downswing_ms),
    _metric("tempo_ratio", "Tempo ratio", Unit.RATIO, MetricGroup.TEMPO, ANY,
            "Backswing time divided by downswing time. Tour players average about 3:1.",
            "", (2.5, 3.5), (P1, P4, P7), _tempo_ratio),
    _metric("head_rise_p1_p4", "Head height at top", Unit.CM, MetricGroup.HEAD, ANY,
            "How far the head moved up or down from address to the top.",
            "+ = up", (-4, 3), (P1, P4), _rise(HEAD, P4)),
    _metric("head_rise_p1_p7", "Head height at impact", Unit.CM, MetricGroup.HEAD, ANY,
            "How far the head moved up or down from address to impact. A big rise often goes with "
            "standing up out of posture; a big dip with fat shots.",
            "+ = up", (-6, 2), (P1, P7), _rise(HEAD, P7)),
    _metric("head_sway_p1_p4", "Head sway at top", Unit.CM, MetricGroup.HEAD, FACE_ON,
            "Sideways head movement from address to the top.",
            AWAY_FROM_TARGET, (-2, 8), (P1, P4), _forward_shift(HEAD, P1, P4, sign=-1.0)),
    _metric("head_shift_p1_p7", "Head position at impact", Unit.CM, MetricGroup.HEAD, FACE_ON,
            "Sideways head position at impact compared with address. Good players usually keep the "
            "head level with or behind its address position.",
            TOWARD_TARGET, (-10, 3), (P1, P7), _forward_shift(HEAD, P1, P7)),
    _metric("head_depth_p1_p7", "Head toward ball at impact", Unit.CM, MetricGroup.HEAD, DTL,
            "Head movement toward or away from the ball from address to impact.",
            TOWARD_BALL, (-4, 5), (P1, P7), _forward_shift(HEAD, P1, P7)),
    _metric("pelvis_sway_p1_p4", "Hip sway at top", Unit.CM, MetricGroup.BODY, FACE_ON,
            "Sideways hip movement away from the target in the backswing. Large values are a sway.",
            AWAY_FROM_TARGET, (-3, 6), (P1, P4), _forward_shift(PELVIS, P1, P4, sign=-1.0)),
    _metric("pelvis_shift_p1_p7", "Hip shift at impact", Unit.CM, MetricGroup.BODY, FACE_ON,
            "Sideways hip movement toward the target by impact. Some shift is good; too much is a slide.",
            TOWARD_TARGET, (3, 15), (P1, P7), _forward_shift(PELVIS, P1, P7)),
    _metric("hip_depth_p1_p4", "Hips toward ball at top", Unit.CM, MetricGroup.BODY, DTL,
            "Hip movement toward the ball from address to the top.",
            TOWARD_BALL, (-4, 4), (P1, P4), _forward_shift(PELVIS, P1, P4)),
    _metric("hip_depth_p1_p7", "Hips toward ball at impact", Unit.CM, MetricGroup.BODY, DTL,
            "Hip movement toward the ball by impact. Large positive values are early extension "
            "(hips thrusting toward the ball and losing the butt line).",
            TOWARD_BALL, (-6, 4), (P1, P7), _forward_shift(PELVIS, P1, P7)),
    _metric("spine_tilt_p1", "Spine tilt at address", Unit.DEGREES, MetricGroup.POSTURE, FACE_ON,
            "Side tilt of the spine at address.", "+ = upper body tilted away from target",
            (3, 12), (P1,), _face_on_spine_tilt(P1)),
    _metric("spine_tilt_p7", "Spine tilt at impact", Unit.DEGREES, MetricGroup.POSTURE, FACE_ON,
            "Side tilt of the spine at impact. Good players are tilted away from the target.",
            "+ = upper body tilted away from target", (15, 35), (P7,), _face_on_spine_tilt(P7)),
    _metric("shoulder_tilt_p7", "Shoulder tilt at impact", Unit.DEGREES, MetricGroup.POSTURE, FACE_ON,
            "Angle of the shoulder line at impact.", "+ = trail shoulder lower",
            (20, 40), (P7,), _shoulder_tilt_p7),
    _metric("spine_angle_p1", "Forward bend at address", Unit.DEGREES, MetricGroup.POSTURE, DTL,
            "How far the spine is bent forward from vertical at address.", "+ = bent toward the ball",
            (30, 48), (P1,), _spine_angle_p1),
    _metric("spine_angle_change_p1_p4", "Posture change at top", Unit.DEGREES, MetricGroup.POSTURE, DTL,
            "Change in forward bend from address to the top.", "+ = more bent over; − = standing up",
            (-6, 4), (P1, P4), _spine_angle_change(P4)),
    _metric("spine_angle_change_p1_p7", "Posture change at impact", Unit.DEGREES, MetricGroup.POSTURE, DTL,
            "Change in forward bend from address to impact. Large negative values mean standing up "
            "out of posture (loss of posture / early extension).",
            "+ = more bent over; − = standing up", (-10, 2), (P1, P7), _spine_angle_change(P7)),
    _metric("lead_elbow_p4", "Lead arm at top", Unit.DEGREES, MetricGroup.ARMS, FACE_ON,
            "Lead elbow angle at the top; 180° is a straight arm. Measured in 2D, so it is approximate.",
            "180 = straight", (150, 180), (P4,), _lead_elbow_p4),
    _metric("hands_forward_p7", "Hands ahead at impact", Unit.CM, MetricGroup.ARMS, FACE_ON,
            "How far the hands are ahead of their address position at impact; a proxy for shaft lean.",
            TOWARD_TARGET, (2, 15), (P1, P7), _forward_shift(HANDS, P1, P7)),
    _metric("hand_path_p2_p6", "Downswing hand path", Unit.CM, MetricGroup.ARMS, DTL,
            "Where the hands are at hip height coming down compared with going back. Positive means "
            "the hands came down further from the body than they went back: an over-the-top tendency.",
            "+ = further from the body coming down", (-15, 3), (P2, P6), _forward_shift(HANDS, P2, P6)),
)


def compute_metrics(context: MeasureContext) -> tuple[MetricValue, ...]:
    """Every metric that applies to the view and whose phases were detected."""
    values = []
    for metric in GOLF_METRICS:
        if not metric.definition.applies_to(context.view) or not context.timeline.has(*metric.needs):
            continue
        reading = metric.compute(context)
        if reading is None or not np.isfinite(reading.value):
            continue
        values.append(MetricValue(metric.definition.key, round(float(reading.value), 2),
                                  round(reading.confidence, 3)))
    return tuple(values)


def _forward_direction(signals: GolfSignals, address: int, view: CameraView) -> Direction:
    """Work out which image direction is 'forward' from the body at address.

    Face-on: the lead side is closer to the target, so forward points from
    the trail shoulder/hip to the lead ones. Down the line: toes point
    toward the ball and the nose leads the ears as the golfer looks down.
    """
    track = signals.track
    frames = slice(max(0, address - 2), address + 3)

    def mean_x(joint: Joint) -> float:
        return float(np.nanmean(track.xy(joint)[frames, 0]))

    hand = signals.handedness
    if view is CameraView.FACE_ON:
        offset = sum(
            mean_x(hand.joint(part, Role.LEAD)) - mean_x(hand.joint(part, Role.TRAIL))
            for part in (BodyPart.SHOULDER, BodyPart.HIP)
        )
        reference = 0.6 * signals.shin_px  # shoulders + hips are well apart face-on
    else:
        toes = np.mean([mean_x(Joint.LEFT_FOOT_INDEX) - mean_x(Joint.LEFT_HEEL),
                        mean_x(Joint.RIGHT_FOOT_INDEX) - mean_x(Joint.RIGHT_HEEL)])
        ears = (mean_x(Joint.LEFT_EAR) + mean_x(Joint.RIGHT_EAR)) / 2
        offset = toes + (mean_x(Joint.NOSE) - ears)
        reference = 0.3 * signals.shin_px
    if not np.isfinite(offset) or offset == 0:
        return Direction(1.0, 0.3)
    return Direction(float(np.sign(offset)), float(np.clip(abs(offset) / reference, 0.3, 1.0)))
