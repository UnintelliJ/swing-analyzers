"""Golf phase detection, auto-split, view detection and metrics on scripted swings."""

from __future__ import annotations

from itertools import pairwise

import pytest

from swing.domain.body import Handedness
from swing.domain.records import CameraView
from swing.pose.smoothing import clean
from swing.sports.base import AnalysisError, AthleteContext
from swing.sports.golf.module import GolfModule
from swing.sports.golf.phases import GolfPhase
from tests.synthetic import Golfer, SwingScript, golfer_track, mirrored, still_track

RIGHT = AthleteContext(Handedness.RIGHT, height_cm=None)


def analyze(track, athlete=RIGHT):
    return GolfModule().analyze(clean(track), athlete)


def metrics_of(swing) -> dict[str, float]:
    return {m.key: m.value for m in swing.metrics}


@pytest.mark.parametrize("fps", [30.0, 60.0, 240.0])
def test_key_phases_match_the_script(fps):
    script = SwingScript()
    result = analyze(golfer_track(Golfer(), fps=fps))

    assert len(result.swings) == 1
    timeline = result.swings[0].timeline
    frame = 1.0 / fps
    # Address can be detected a little after the true takeaway (slow start).
    assert script.address_s - 2 * frame <= timeline.frame(GolfPhase.P1) / fps <= script.address_s + 0.12
    assert timeline.frame(GolfPhase.P4) / fps == pytest.approx(script.top_s, abs=0.05 + frame)
    assert timeline.frame(GolfPhase.P7) / fps == pytest.approx(script.impact_s, abs=2 * frame)
    assert timeline.has(*GolfPhase)


def test_tempo_ratio_reflects_backswing_and_downswing_times():
    result = analyze(golfer_track(Golfer(scripts=(SwingScript(backswing_s=0.9, downswing_s=0.3),))))
    values = metrics_of(result.swings[0])
    assert values["tempo_ratio"] == pytest.approx(3.0, rel=0.15)
    assert values["downswing_ms"] == pytest.approx(300, abs=25)


def test_long_recording_is_split_into_each_swing():
    golfer = Golfer(scripts=(SwingScript(), SwingScript(), SwingScript()), gap_s=2.0)
    result = analyze(golfer_track(golfer, fps=60))
    assert len(result.swings) == 3
    starts = [s.start_frame for s in result.swings]
    assert starts == sorted(starts)
    for earlier, later in pairwise(result.swings):
        assert earlier.end_frame <= later.start_frame


def test_standing_still_is_not_a_swing():
    with pytest.raises(AnalysisError, match="No full swing"):
        analyze(still_track())


@pytest.mark.parametrize("view", list(CameraView))
def test_camera_view_is_detected(view):
    result = analyze(golfer_track(Golfer(view=view)))
    assert result.view is view
    assert result.view_detected


def test_view_given_by_user_wins():
    result = analyze(golfer_track(Golfer(view=CameraView.DTL)),
                     AthleteContext(Handedness.RIGHT, None, CameraView.FACE_ON))
    assert result.view is CameraView.FACE_ON
    assert not result.view_detected


def test_face_on_metrics_have_the_documented_signs():
    # Pelvis shifts 50 px toward the target and the head drops 30 px by impact.
    golfer = Golfer(pelvis_toward_target_at_impact=50, head_drop_at_impact=30)
    values = metrics_of(analyze(golfer_track(golfer)).swings[0])
    cm_per_px = 0.246 * 175 / 150  # default height, synthetic shin of 150 px
    assert values["pelvis_shift_p1_p7"] == pytest.approx(50 * cm_per_px, rel=0.05)
    assert values["head_rise_p1_p7"] == pytest.approx(-30 * cm_per_px, rel=0.05)
    assert values["head_shift_p1_p7"] == pytest.approx(50 * cm_per_px, rel=0.05)  # head moves with the body here
    assert values["lead_elbow_p4"] == pytest.approx(180, abs=1)


def test_left_handed_golfer_gets_the_same_numbers_as_mirror_image():
    golfer = Golfer(pelvis_toward_target_at_impact=40, head_drop_at_impact=20)
    track = golfer_track(golfer)
    right = metrics_of(analyze(track).swings[0])
    left = metrics_of(analyze(mirrored(track), AthleteContext(Handedness.LEFT, None)).swings[0])
    assert right.keys() == left.keys()
    for key, value in right.items():
        assert left[key] == pytest.approx(value, abs=0.05), key


def test_handheld_camera_drift_does_not_look_like_body_movement():
    golfer = Golfer(head_drop_at_impact=20)
    steady = metrics_of(analyze(golfer_track(golfer)).swings[0])
    panning = metrics_of(analyze(golfer_track(golfer, drift_px_per_s=40)).swings[0])
    for key in ("head_shift_p1_p7", "pelvis_shift_p1_p7", "head_rise_p1_p7", "pelvis_sway_p1_p4"):
        assert panning[key] == pytest.approx(steady[key], abs=0.3), key


def test_dtl_spine_angle_and_only_dtl_metrics():
    result = analyze(golfer_track(Golfer(view=CameraView.DTL)))
    values = metrics_of(result.swings[0])
    assert "spine_angle_p1" in values and "pelvis_shift_p1_p7" not in values
    # Shoulders 120 px ahead of the hips over a 240 px torso -> ~26.6 degrees forward.
    assert values["spine_angle_p1"] == pytest.approx(26.6, abs=0.5)
    assert values["spine_angle_change_p1_p7"] == pytest.approx(0, abs=0.5)


def test_known_height_scales_distances():
    golfer = Golfer(pelvis_toward_target_at_impact=50)
    short = metrics_of(analyze(golfer_track(golfer), AthleteContext(Handedness.RIGHT, 160)).swings[0])
    tall = metrics_of(analyze(golfer_track(golfer), AthleteContext(Handedness.RIGHT, 200)).swings[0])
    assert tall["pelvis_shift_p1_p7"] / short["pelvis_shift_p1_p7"] == pytest.approx(200 / 160, rel=0.01)
