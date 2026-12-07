"""Golf swing phases (the P-system) and how to find them in a pose track.

Without club tracking we approximate the club-based positions from the hands:

    P2 / P6 / P8  "shaft parallel"   -> hands cross hip height
    P3 / P5       "lead arm parallel" -> lead wrist crosses lead-shoulder height
    P9            "trail arm parallel" -> trail wrist crosses trail-shoulder height

These are approximations and are documented as such in the UI.
"""

from __future__ import annotations

from enum import Enum

import numpy as np

from swing.domain.phases import PhaseTimeline
from swing.sports.golf.signals import GolfSignals, SwingWindow


class GolfPhase(Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"
    P5 = "P5"
    P6 = "P6"
    P7 = "P7"
    P8 = "P8"
    P9 = "P9"
    P10 = "P10"

    @property
    def label(self) -> str:
        return _INFO[self][0]

    @property
    def description(self) -> str:
        return _INFO[self][1]


_INFO: dict[GolfPhase, tuple[str, str]] = {
    GolfPhase.P1: ("Address", "Set up, just before the takeaway starts."),
    GolfPhase.P2: ("Takeaway", "Shaft parallel to the ground in the backswing (hands at hip height)."),
    GolfPhase.P3: ("Lead arm parallel", "Lead arm parallel to the ground in the backswing."),
    GolfPhase.P4: ("Top", "Top of the backswing: hands at their highest."),
    GolfPhase.P5: ("Lead arm parallel (down)", "Lead arm parallel to the ground in the downswing."),
    GolfPhase.P6: ("Delivery", "Shaft parallel in the downswing (hands at hip height)."),
    GolfPhase.P7: ("Impact", "Hands back at their address position at speed."),
    GolfPhase.P8: ("Release", "Shaft parallel after impact (hands at hip height)."),
    GolfPhase.P9: ("Trail arm parallel", "Trail arm parallel to the ground in the follow-through."),
    GolfPhase.P10: ("Finish", "Motion has stopped in the finish."),
}

# Hands count as still below this speed (shin lengths per second)...
STILL_SPEED_FLOOR = 0.6
# ...or below this multiple of the pose jitter measured before the swing,
# whichever is larger. Scaling with jitter rather than with the swing's
# peak speed keeps the slow first inches of the takeaway out of "address".
STILL_JITTER_MULTIPLE = 4.0
JITTER_PERCENTILE = 20
STILL_DURATION_S = 0.15
MAX_BACKSWING_S = 2.5
MAX_DOWNSWING_S = 0.7
TOP_SEARCH_S = 1.6
# Frames whose hands are within this many shins of the highest point count as "at the top".
TOP_BAND_SHINS = 0.1
# The finish is where hand speed first drops below this fraction of the swing's peak.
FINISH_FRACTION_OF_PEAK = 0.12
# Hands at impact should be within this many shin lengths of address.
IMPACT_TOLERANCE_SHINS = 1.0


def detect_phases(signals: GolfSignals, window: SwingWindow) -> PhaseTimeline[GolfPhase] | None:
    """Locate each phase of the swing whose fastest moment is window.peak.

    Returns None if the motion doesn't look like a full swing (hands never
    get above the shoulders). Frame indexes are the track's own.
    """
    fps = signals.fps
    lo, hi, peak = window.start, window.end - 1, window.peak
    hand_y = signals.hands[:, 1]
    still_len = max(2, round(STILL_DURATION_S * fps))
    penalties = 0.0

    # P4: the hands often hover at the top for a few frames. The top is
    # where they reverse direction: the slowest frame near their highest point.
    top_lo = max(lo, peak - int(TOP_SEARCH_S * fps))
    highest = _nanargmin(hand_y, top_lo, peak + 1)
    if highest is None or not hand_y[highest] < signals.shoulders_y[highest]:
        return None
    near_top = np.flatnonzero(hand_y[top_lo : peak + 1] <= hand_y[highest] + TOP_BAND_SHINS * signals.shin_px)
    candidates = near_top + top_lo
    top = int(candidates[np.nanargmin(signals.hand_speed[candidates])])

    # P1: the last moment the hands were still *and low* before the top.
    # "Low" matters: many golfers pause at the top long enough to look
    # still, and that pause must not be mistaken for address.
    address_lo = max(lo, top - int(MAX_BACKSWING_S * fps))
    hands_low = hand_y >= (signals.shoulders_y + signals.hips_y) / 2  # below mid-torso (y grows down)
    # Jitter from the stillest frames before the top, not the median: a clip that
    # starts just before the takeaway is mostly takeaway, which would inflate it.
    before_top = signals.hand_speed[address_lo : max(address_lo + 1, top - int(0.3 * fps))]
    jitter = np.nanpercentile(before_top, JITTER_PERCENTILE) if np.any(np.isfinite(before_top)) else 0.0
    still = max(STILL_SPEED_FLOOR, STILL_JITTER_MULTIPLE * float(np.nan_to_num(jitter)))
    address = _last_still_end(signals.hand_speed, still, still_len, address_lo, top, hands_low)
    if address is None:
        low_speed = np.where(hands_low, signals.hand_speed, np.nan)
        address = _nanargmin(low_speed, address_lo, max(address_lo + 1, top - still_len))
        penalties += 0.25
        if address is None:
            return None

    # P7: hands come back closest to where they were at address.
    impact_hi = min(hi, top + int(MAX_DOWNSWING_S * fps))
    distance = np.linalg.norm(signals.hands - signals.hands[address], axis=1)
    impact = _nanargmin(distance, top + 1, impact_hi + 1)
    if impact is None:
        return None
    if distance[impact] > IMPACT_TOLERANCE_SHINS * signals.shin_px:
        penalties += 0.2

    frames = {GolfPhase.P1: address, GolfPhase.P4: top, GolfPhase.P7: impact}
    hips_y, lead_sh_y, trail_sh_y = signals.hips_y, signals.lead_shoulder_y, signals.trail_shoulder_y
    lead_wr_y, trail_wr_y = signals.lead_wrist[:, 1], signals.trail_wrist[:, 1]

    # Backswing: hands rise through hip height, then lead arm through shoulder height.
    # (y grows downward, so "rising through" means value - level goes negative.)
    p2 = _crossing(hips_y - hand_y, address + 1, top)
    p3 = _crossing(lead_sh_y - lead_wr_y, (p2 or address) + 1, top)
    # Downswing: the same crossings in reverse.
    # At low frame rates P5/P6 can land on the impact frame itself.
    p5 = _crossing(lead_wr_y - lead_sh_y, top + 1, impact)
    p6 = _crossing(hand_y - hips_y, (p5 or top) + 1, impact)
    # Follow-through.
    p8 = _crossing(hips_y - hand_y, impact + 1, hi)
    p9 = _crossing(trail_sh_y - trail_wr_y, (p8 or impact) + 1, hi)
    for phase, frame in ((GolfPhase.P2, p2), (GolfPhase.P3, p3), (GolfPhase.P5, p5),
                         (GolfPhase.P6, p6), (GolfPhase.P8, p8), (GolfPhase.P9, p9)):
        if frame is None:
            penalties += 0.05
        else:
            frames[phase] = frame

    # P10: the hands have all but stopped after the follow-through.
    after = max(frames.values())
    stopped = signals.hand_speed < FINISH_FRACTION_OF_PEAK * signals.hand_speed[peak]
    finish = _first(stopped, after + 1, hi + 1)
    if finish is None:
        finish = _nanargmin(signals.hand_speed, after + 1, hi + 1)
        penalties += 0.1
    if finish is not None:
        frames[GolfPhase.P10] = finish

    visibility = float(np.mean(signals.wrist_visibility[address:impact + 1]))
    confidence = float(np.clip((1.0 - penalties) * visibility, 0.0, 1.0))
    return PhaseTimeline(frames, confidence)


def _nanargmin(values: np.ndarray, start: int, stop: int) -> int | None:
    segment = values[start:stop]
    if segment.size == 0 or np.all(np.isnan(segment)):
        return None
    return start + int(np.nanargmin(segment))


def _first(condition: np.ndarray, start: int, stop: int) -> int | None:
    hits = np.flatnonzero(condition[start:stop])
    return start + int(hits[0]) if hits.size else None


def _crossing(margin: np.ndarray, start: int, stop: int) -> int | None:
    """Frame in [start, stop] nearest to where `margin` first turns >= 0.

    `margin` is how far past a level a body point is. Picking the nearer of
    the two frames around the crossing halves the timing error at low fps.
    """
    hit = _first(margin >= 0, start, stop + 1)
    if hit is None:
        return None
    if hit > start and abs(margin[hit - 1]) < abs(margin[hit]):
        return hit - 1
    return hit


def _last_still_end(speed: np.ndarray, threshold: float, length: int, start: int, stop: int,
                    allowed: np.ndarray) -> int | None:
    """Last frame t in [start, stop), with allowed[t], ending a run of `length` still frames."""
    for t in range(stop - 1, start + length - 2, -1):
        run = speed[t - length + 1 : t + 1]
        if allowed[t] and run.size == length and np.all(run < threshold):
            return t
    return None
