"""Golf faults and the metric thresholds that reveal them.

Onsets sit just outside each metric's typical range (see metrics.py), so a
borderline value isn't flagged; "severe" is where most coaches would call
it a clear problem. Like the typical ranges, these are heuristics.
"""

from __future__ import annotations

from swing.domain.diagnosis import BodyRegion as B
from swing.domain.diagnosis import Direction, FaultDefinition, Guide, ThresholdRule
from swing.domain.records import CameraView
from swing.domain.records import ShotOutcome as O

ANY = frozenset(CameraView)
FACE_ON = frozenset({CameraView.FACE_ON})
DTL = frozenset({CameraView.DTL})
ABOVE, BELOW = Direction.ABOVE, Direction.BELOW


def _fault(key: str, name: str, summary: str, why: str, phase: str, views: frozenset[CameraView],
           rules: list[tuple[str, Direction, float, float]], focus: list[B], guides: list[Guide],
           drills: list[str], causes: list[O], priority: int) -> FaultDefinition:
    return FaultDefinition(
        key=key, name=name, summary=summary, why_it_matters=why, phase=phase, views=views,
        rules=tuple(ThresholdRule(*r) for r in rules), focus=tuple(focus), guides=tuple(guides),
        drills=tuple(drills), causes=tuple(causes), priority=priority,
    )


GOLF_FAULTS: tuple[FaultDefinition, ...] = (
    # --- setup -------------------------------------------------------------
    _fault(
        "setup_too_upright", "Too upright at address",
        "Not enough forward bend from the hips at address.",
        "Standing tall makes the arms swing around the body on a flat path, and most golfers then stand up "
        "even more through the ball, which leads to thin and topped shots.",
        "P1", DTL, [("spine_angle_p1", BELOW, 30, 20)],
        [B.SPINE, B.PELVIS], [Guide.SPINE_LINE],
        ["club_on_spine_hinge", "arms_hang_setup"], [O.THIN, O.TOP], 3,
    ),
    _fault(
        "setup_too_bent", "Too bent over at address",
        "Bending too far forward from the hips at address.",
        "Hunching over is hard to hold, so the body usually rises out of it during the swing, and the arms "
        "get trapped too steep. Contact gets inconsistent: fat one swing, thin the next.",
        "P1", DTL, [("spine_angle_p1", ABOVE, 48, 58)],
        [B.SPINE, B.HEAD], [Guide.SPINE_LINE],
        ["club_on_spine_hinge", "arms_hang_setup"], [O.FAT, O.THIN], 3,
    ),
    # --- backswing ------------------------------------------------------------
    _fault(
        "sway", "Hip sway in the backswing",
        "The hips slide away from the target instead of turning.",
        "Swaying moves the bottom of the swing back, so you have to slide forward again just to reach the "
        "ball. If the timing is off you hit it fat or thin, and it costs power because the body isn't coiling.",
        "P4", FACE_ON, [("pelvis_sway_p1_p4", ABOVE, 6, 12)],
        [B.PELVIS, B.TRAIL_LEG], [Guide.HIP_LINES],
        ["stick_outside_trail_hip", "ball_under_trail_foot", "feet_together"], [O.FAT, O.THIN, O.PUSH], 3,
    ),
    _fault(
        "head_sway", "Head drifts back in the backswing",
        "The head moves well away from the target on the way back.",
        "Some head movement is normal, but a big drift takes the centre of the swing with it. Getting back "
        "to the ball then depends on timing, and the low point moves around.",
        "P4", FACE_ON, [("head_sway_p1_p4", ABOVE, 8, 14)],
        [B.HEAD], [Guide.HEAD_LINE, Guide.HEAD_BOX],
        ["shadow_head_drill", "stick_outside_trail_hip", "feet_together"], [O.FAT, O.THIN], 2,
    ),
    _fault(
        "bent_lead_arm", "Lead arm collapses at the top",
        "The lead elbow bends a lot at the top of the backswing.",
        "A collapsed lead arm shrinks the swing's width and arc. You have to re-straighten it on the way "
        "down to find the ball, which costs distance and makes contact less repeatable.",
        "P4", FACE_ON, [("lead_elbow_p4", BELOW, 150, 130)],
        [B.LEAD_ARM], [],
        ["three_quarter_hold", "wide_takeaway"], [O.THIN, O.TOP], 1,
    ),
    _fault(
        "tempo_off", "Tempo out of rhythm",
        "The backswing-to-downswing timing is far from the roughly 3:1 rhythm most good players share.",
        "A ratio well under 3:1 usually means a rushed backswing or a forced transition; well over it often "
        "means the backswing drifts and the downswing has to hurry. Either way, sequencing suffers.",
        "P4", ANY, [("tempo_ratio", BELOW, 2.4, 1.8), ("tempo_ratio", ABOVE, 3.7, 4.6)],
        [B.HANDS], [],
        ["tempo_count", "pause_at_top", "feet_together"], [], 1,
    ),
    # --- downswing ---------------------------------------------------------
    _fault(
        "over_the_top", "Over the top",
        "The hands come down further from the body than they went back.",
        "An outside-in path is the classic cause of slices and pulls: the club cuts across the ball. It "
        "often starts with the shoulders spinning open first in transition.",
        "P6", DTL, [("hand_path_p2_p6", ABOVE, 3, 10)],
        [B.HANDS, B.TRAIL_ARM, B.SHOULDERS], [Guide.HAND_CHECKPOINT],
        ["headcover_outside_ball", "trail_elbow_pump", "closed_stance_drill"], [O.SLICE, O.PULL], 2,
    ),
    _fault(
        "early_extension", "Early extension",
        "The hips thrust toward the ball in the downswing.",
        "When the hips move toward the ball there's no room for the arms, so the hands flip or the club "
        "goes out toward the heel: blocks, hooks, thin shots and shanks.",
        "P7", DTL, [("hip_depth_p1_p7", ABOVE, 4, 10), ("hip_depth_p1_p4", ABOVE, 4, 9)],
        [B.PELVIS, B.SPINE], [Guide.BUTT_LINE, Guide.SPINE_LINE],
        ["butt_to_wall", "chair_drill", "club_on_spine_hinge"], [O.PUSH, O.HOOK, O.SHANK, O.THIN], 3,
    ),
    _fault(
        "loss_of_posture", "Standing up out of posture",
        "The forward bend from address is lost as you swing.",
        "Standing up raises the bottom of the swing and changes the distance to the ball, so you have to "
        "save the shot with your hands. Thin and topped shots are the usual result.",
        "P7", DTL, [("spine_angle_change_p1_p7", BELOW, -10, -18), ("spine_angle_change_p1_p4", BELOW, -6, -12)],
        [B.SPINE, B.HEAD], [Guide.SPINE_LINE],
        ["butt_to_wall", "mirror_posture_rehearsal", "club_on_spine_hinge"], [O.THIN, O.TOP, O.PUSH], 3,
    ),
    _fault(
        "moving_toward_ball", "Moving toward the ball",
        "The head and upper body move toward the ball by impact.",
        "Getting closer to the ball in the downswing brings the club's heel into play. Shanks and heel "
        "strikes are the classic result, and it usually comes together with early extension.",
        "P7", DTL, [("head_depth_p1_p7", ABOVE, 5, 10)],
        [B.HEAD, B.PELVIS], [Guide.HEAD_BOX, Guide.BUTT_LINE],
        ["butt_to_wall", "chair_drill", "mirror_posture_rehearsal"], [O.SHANK, O.PUSH, O.THIN], 2,
    ),
    _fault(
        "head_dip", "Head drops through impact",
        "The head moves down noticeably between address and impact.",
        "A big dip lowers the bottom of the swing, so the club reaches the ground before the ball. Fat "
        "shots are the usual result, and it often comes from the knees and chest collapsing in the downswing.",
        "P7", ANY, [("head_rise_p1_p7", BELOW, -6, -12)],
        [B.HEAD, B.SPINE], [Guide.HEAD_BOX],
        ["shadow_head_drill", "mirror_posture_rehearsal", "towel_behind_ball"], [O.FAT, O.SHANK], 2,
    ),
    _fault(
        "head_lift", "Head rises through impact",
        "The head moves up between address and impact.",
        "Rising raises the bottom of the swing, so the club catches the ball low on the face or misses the "
        "bottom of it. Thin and topped shots follow.",
        "P7", ANY, [("head_rise_p1_p7", ABOVE, 2, 7)],
        [B.HEAD, B.SPINE], [Guide.HEAD_BOX],
        ["shadow_head_drill", "look_at_back_of_ball", "mirror_posture_rehearsal"], [O.THIN, O.TOP], 2,
    ),
    _fault(
        "slide", "Hip slide in the downswing",
        "The hips slide toward the target instead of turning.",
        "Some shift is good, but sliding too far leaves the hips blocking the arms and the club face open. "
        "Pushes and slices follow, or a flip of the hands to save it.",
        "P7", FACE_ON, [("pelvis_shift_p1_p7", ABOVE, 15, 25)],
        [B.PELVIS, B.LEAD_LEG], [Guide.HIP_LINES],
        ["stick_outside_lead_hip", "belt_buckle_turn", "hold_the_finish"], [O.PUSH, O.SLICE], 3,
    ),
    _fault(
        "no_weight_shift", "Weight stays back",
        "The hips don't shift toward the target by impact.",
        "Without a shift toward the target the bottom of the swing stays behind the ball. You hit the "
        "ground first, or catch the ball on the way up: fat, thin and weak slices.",
        "P7", FACE_ON, [("pelvis_shift_p1_p7", BELOW, 3, -3)],
        [B.PELVIS, B.LEAD_LEG], [Guide.HIP_LINES],
        ["step_drill", "hold_the_finish", "towel_behind_ball"], [O.FAT, O.THIN, O.SLICE], 3,
    ),
    _fault(
        "head_ahead", "Head ahead of the ball at impact",
        "The head moves toward the target by impact.",
        "When the upper body gets ahead, the club comes in steep and across the ball. Pulls and slices "
        "follow, plus deep divots.",
        "P7", FACE_ON, [("head_shift_p1_p7", ABOVE, 3, 9)],
        [B.HEAD, B.SHOULDERS], [Guide.HEAD_LINE],
        ["look_at_back_of_ball", "trail_shoulder_tilt"], [O.SLICE, O.PULL, O.FAT], 2,
    ),
    _fault(
        "upper_body_ahead", "Not enough tilt at impact",
        "The spine and shoulders are too level at impact.",
        "Good players are tilted away from the target at impact, which lets the club swing up the target "
        "line. Without that tilt the upper body leads, and the path goes steep and left of target.",
        "P7", FACE_ON, [("spine_tilt_p7", BELOW, 15, 5), ("shoulder_tilt_p7", BELOW, 20, 10)],
        [B.SPINE, B.SHOULDERS], [Guide.SPINE_LINE],
        ["trail_shoulder_tilt", "look_at_back_of_ball"], [O.SLICE, O.PULL, O.THIN], 2,
    ),
    _fault(
        "flip", "Hands behind the ball at impact",
        "The hands are level with or behind their address position at impact.",
        "The club head passes the hands before the ball (a flip), adding loft and moving the bottom of the "
        "swing back. Fat, thin and high weak shots are typical, and hooks when the face closes fast.",
        "P7", FACE_ON, [("hands_forward_p7", BELOW, 2, -4)],
        [B.HANDS, B.LEAD_ARM], [],
        ["impact_bag", "hold_angle_half_swings", "towel_behind_ball"], [O.FAT, O.THIN, O.HOOK], 2,
    ),
)
