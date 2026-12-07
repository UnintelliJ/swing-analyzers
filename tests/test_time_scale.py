"""Detecting slow-motion clips that were exported at normal speed."""

from __future__ import annotations

import numpy as np
import pytest

from swing.analysis.geometry import gaussian_smooth_1d
from swing.analysis.time_scale import analyze_with_time_scale
from swing.domain.body import Handedness
from swing.pose.smoothing import clean
from swing.sports.base import AnalysisError, AthleteContext
from swing.sports.golf.module import GolfModule
from swing.sports.golf.phases import GolfPhase
from tests.synthetic import Golfer, SwingScript, golfer_track, still_track

GOLF = GolfModule()
RIGHT = AthleteContext(Handedness.RIGHT, None)
TYPICAL_GOLFER = Golfer()


def exported(real_fps: float, file_fps: float, golfer: Golfer = TYPICAL_GOLFER):
    """A swing filmed at real_fps, saved as a file that plays at file_fps (slowed down)."""
    return golfer_track(golfer, fps=real_fps).with_fps(file_fps)


@pytest.mark.parametrize(("real_fps", "file_fps", "factor"), [
    (240, 30, 8), (120, 30, 4), (240, 60, 4),
])
def test_slowed_exports_are_detected(real_fps, file_fps, factor):
    timed = analyze_with_time_scale(GOLF, exported(real_fps, file_fps), RIGHT)
    assert timed.slowmo_factor == pytest.approx(factor)
    downswing = timed.analysis.swings[0]
    frames = downswing.timeline.frame(GolfPhase.P7) - downswing.timeline.frame(GolfPhase.P4)
    assert frames / real_fps == pytest.approx(0.3, abs=0.03)  # the scripted real-time downswing


def test_real_time_video_is_left_alone():
    timed = analyze_with_time_scale(GOLF, golfer_track(Golfer(), fps=30), RIGHT)
    assert timed.slowmo_factor == 1.0
    assert timed.plausibility > 0.8


def test_a_slow_swinger_at_normal_speed_is_not_mistaken_for_slow_mo():
    slow = Golfer(scripts=(SwingScript(backswing_s=1.4, downswing_s=0.5),))
    assert analyze_with_time_scale(GOLF, golfer_track(slow, fps=30), RIGHT).slowmo_factor == 1.0


def test_a_2x_slowdown_is_left_at_normal_speed():
    # 120 fps exported at 60 fps times out like a slow swinger filmed at a real 60 fps,
    # which is common, so detection doesn't guess; the user can set the frame rate.
    assert analyze_with_time_scale(GOLF, exported(120, 60), RIGHT).slowmo_factor == 1.0


def test_a_slow_swinger_at_60_fps_is_not_mistaken_for_slow_mo():
    slow = Golfer(scripts=(SwingScript(backswing_s=1.4, downswing_s=0.5),))
    assert analyze_with_time_scale(GOLF, golfer_track(slow, fps=60), RIGHT).slowmo_factor == 1.0


def test_a_swing_with_impossible_rhythm_is_trusted_less():
    from swing.domain.phases import PhaseTimeline
    from swing.sports.golf.module import _discount_implausible_timing

    fps = 120
    human = PhaseTimeline({GolfPhase.P1: 0, GolfPhase.P4: 96, GolfPhase.P7: 132}, 0.9)  # 0.8 s / 0.3 s
    backwards = PhaseTimeline({GolfPhase.P1: 0, GolfPhase.P4: 30, GolfPhase.P7: 66}, 0.9)  # 0.25 s / 0.3 s
    assert _discount_implausible_timing(human, fps).confidence > 0.85
    assert _discount_implausible_timing(backwards, fps).confidence < 0.45
    assert dict(_discount_implausible_timing(backwards, fps).items()) == dict(backwards.items())


def test_native_high_frame_rate_files_are_already_real_time():
    assert analyze_with_time_scale(GOLF, golfer_track(Golfer(), fps=240), RIGHT).slowmo_factor == 1.0


def test_no_swing_at_any_speed_raises():
    with pytest.raises(AnalysisError):
        analyze_with_time_scale(GOLF, still_track(), RIGHT)


def test_a_pause_at_the_top_is_not_mistaken_for_address():
    # Hands held still at the top for 0.4 s, longer than the stillness window.
    script = SwingScript(pause_s=0.4)
    swing = GOLF.analyze(clean(golfer_track(Golfer(scripts=(script,)), fps=120)), RIGHT).swings[0]
    assert swing.timeline.frame(GolfPhase.P1) / 120 == pytest.approx(script.address_s, abs=0.1)
    assert swing.timeline.frame(GolfPhase.P7) / 120 == pytest.approx(script.impact_s, abs=0.03)


def test_smoothing_keeps_length_when_the_kernel_is_longer_than_the_clip():
    signal = np.arange(20, dtype=float)
    assert gaussian_smooth_1d(signal, sigma_frames=30).shape == signal.shape
