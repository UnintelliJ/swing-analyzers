"""Skeleton vocabulary: joints, body sides, and the lead/trail mapping.

The canonical skeleton is MediaPipe's 33-landmark topology. Any other pose
model is mapped into it by its adapter, so analysis code never depends on
which model produced a track.

Handedness knowledge lives here and only here: metrics ask for the *lead*
wrist, never for "the left wrist if right-handed".
"""

from __future__ import annotations

from enum import Enum, IntEnum


class Joint(IntEnum):
    """Canonical joints. The value is the joint's column in a PoseTrack."""

    NOSE = 0
    LEFT_EYE_INNER = 1
    LEFT_EYE = 2
    LEFT_EYE_OUTER = 3
    RIGHT_EYE_INNER = 4
    RIGHT_EYE = 5
    RIGHT_EYE_OUTER = 6
    LEFT_EAR = 7
    RIGHT_EAR = 8
    MOUTH_LEFT = 9
    MOUTH_RIGHT = 10
    LEFT_SHOULDER = 11
    RIGHT_SHOULDER = 12
    LEFT_ELBOW = 13
    RIGHT_ELBOW = 14
    LEFT_WRIST = 15
    RIGHT_WRIST = 16
    LEFT_PINKY = 17
    RIGHT_PINKY = 18
    LEFT_INDEX = 19
    RIGHT_INDEX = 20
    LEFT_THUMB = 21
    RIGHT_THUMB = 22
    LEFT_HIP = 23
    RIGHT_HIP = 24
    LEFT_KNEE = 25
    RIGHT_KNEE = 26
    LEFT_ANKLE = 27
    RIGHT_ANKLE = 28
    LEFT_HEEL = 29
    RIGHT_HEEL = 30
    LEFT_FOOT_INDEX = 31
    RIGHT_FOOT_INDEX = 32

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


JOINT_COUNT = len(Joint)


class Side(Enum):
    LEFT = "left"
    RIGHT = "right"

    @property
    def opposite(self) -> Side:
        return Side.RIGHT if self is Side.LEFT else Side.LEFT


class BodyPart(Enum):
    """A paired body part; combine with a Side (or Role) to get a Joint."""

    EAR = "ear"
    SHOULDER = "shoulder"
    ELBOW = "elbow"
    WRIST = "wrist"
    HIP = "hip"
    KNEE = "knee"
    ANKLE = "ankle"
    HEEL = "heel"
    FOOT_INDEX = "foot_index"

    def on(self, side: Side) -> Joint:
        return Joint[f"{side.name}_{self.name}"]


class Role(Enum):
    """Which side of the body leads toward the target."""

    LEAD = "lead"
    TRAIL = "trail"


class Handedness(Enum):
    RIGHT = "right"
    LEFT = "left"

    def side_of(self, role: Role) -> Side:
        # A right-handed golfer's left side is closest to the target.
        lead = Side.LEFT if self is Handedness.RIGHT else Side.RIGHT
        return lead if role is Role.LEAD else lead.opposite

    def joint(self, part: BodyPart, role: Role) -> Joint:
        return part.on(self.side_of(role))


# Bones drawn in the overlay. Face points are left out on purpose: they add
# clutter and the analysis only uses the nose and ears.
SKELETON_EDGES: tuple[tuple[Joint, Joint], ...] = (
    (Joint.LEFT_EAR, Joint.NOSE),
    (Joint.NOSE, Joint.RIGHT_EAR),
    (Joint.LEFT_SHOULDER, Joint.RIGHT_SHOULDER),
    (Joint.LEFT_SHOULDER, Joint.LEFT_ELBOW),
    (Joint.LEFT_ELBOW, Joint.LEFT_WRIST),
    (Joint.RIGHT_SHOULDER, Joint.RIGHT_ELBOW),
    (Joint.RIGHT_ELBOW, Joint.RIGHT_WRIST),
    (Joint.LEFT_SHOULDER, Joint.LEFT_HIP),
    (Joint.RIGHT_SHOULDER, Joint.RIGHT_HIP),
    (Joint.LEFT_HIP, Joint.RIGHT_HIP),
    (Joint.LEFT_HIP, Joint.LEFT_KNEE),
    (Joint.LEFT_KNEE, Joint.LEFT_ANKLE),
    (Joint.LEFT_ANKLE, Joint.LEFT_HEEL),
    (Joint.LEFT_HEEL, Joint.LEFT_FOOT_INDEX),
    (Joint.LEFT_ANKLE, Joint.LEFT_FOOT_INDEX),
    (Joint.RIGHT_HIP, Joint.RIGHT_KNEE),
    (Joint.RIGHT_KNEE, Joint.RIGHT_ANKLE),
    (Joint.RIGHT_ANKLE, Joint.RIGHT_HEEL),
    (Joint.RIGHT_HEEL, Joint.RIGHT_FOOT_INDEX),
    (Joint.RIGHT_ANKLE, Joint.RIGHT_FOOT_INDEX),
)
