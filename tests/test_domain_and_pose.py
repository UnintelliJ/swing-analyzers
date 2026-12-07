"""Domain value objects and pose cleanup."""

from __future__ import annotations

import numpy as np
import pytest

from swing.domain.body import BodyPart, Handedness, Joint, Role
from swing.domain.phases import PhaseTimeline
from swing.domain.pose import FrameSize, PoseTrack
from swing.domain.records import ProfileDraft
from swing.pose.smoothing import fill_gaps, smooth
from swing.sports.golf.phases import GolfPhase

SIZE = FrameSize(100, 100)


def track_of(values: np.ndarray, fps: float = 120.0) -> PoseTrack:
    """A track where every joint follows the same (frames, 2) path."""
    xy = np.repeat(values[:, None, :], 33, axis=1)
    return PoseTrack(xy, np.ones(xy.shape[:2]), fps, SIZE)


class TestHandedness:
    def test_right_handed_golfer_leads_with_the_left_side(self):
        assert Handedness.RIGHT.joint(BodyPart.WRIST, Role.LEAD) is Joint.LEFT_WRIST
        assert Handedness.RIGHT.joint(BodyPart.WRIST, Role.TRAIL) is Joint.RIGHT_WRIST

    def test_left_handed_is_the_mirror(self):
        assert Handedness.LEFT.joint(BodyPart.SHOULDER, Role.LEAD) is Joint.RIGHT_SHOULDER


class TestPoseTrack:
    def test_arrays_are_read_only_and_copied(self):
        source = np.zeros((3, 33, 2))
        track = PoseTrack(source, np.ones((3, 33)), 30, SIZE)
        source[0, 0, 0] = 99  # changing the caller's array must not change the track
        assert track.positions[0, 0, 0] == 0
        with pytest.raises(ValueError):
            track.positions[0, 0, 0] = 1

    @pytest.mark.parametrize("shape", [(3, 32, 2), (3, 33, 3), (0, 33, 2)])
    def test_rejects_bad_shapes(self, shape):
        with pytest.raises(ValueError):
            PoseTrack(np.zeros(shape), np.ones(shape[:2]), 30, SIZE)

    def test_rejects_nonpositive_fps(self):
        with pytest.raises(ValueError):
            PoseTrack(np.zeros((1, 33, 2)), np.ones((1, 33)), 0, SIZE)


class TestPhaseTimeline:
    def test_phases_must_be_in_order(self):
        with pytest.raises(ValueError, match="before an earlier phase"):
            PhaseTimeline({GolfPhase.P1: 10, GolfPhase.P4: 5}, 1.0)

    def test_equal_frames_are_allowed_at_low_fps(self):
        timeline = PhaseTimeline({GolfPhase.P5: 7, GolfPhase.P6: 7}, 0.5)
        assert timeline.frame(GolfPhase.P6) == 7

    def test_items_are_chronological_regardless_of_input_order(self):
        timeline = PhaseTimeline({GolfPhase.P7: 30, GolfPhase.P1: 0, GolfPhase.P4: 20}, 1.0)
        assert [p for p, _ in timeline.items()] == [GolfPhase.P1, GolfPhase.P4, GolfPhase.P7]

    def test_missing_phase(self):
        timeline = PhaseTimeline({GolfPhase.P1: 0}, 1.0)
        assert timeline.get(GolfPhase.P2) is None
        with pytest.raises(KeyError):
            timeline.frame(GolfPhase.P2)

    def test_confidence_range(self):
        with pytest.raises(ValueError):
            PhaseTimeline({GolfPhase.P1: 0}, 1.5)


class TestProfileDraft:
    def test_name_is_trimmed(self):
        assert ProfileDraft("  Owen ", Handedness.RIGHT).name == "Owen"

    @pytest.mark.parametrize("kwargs", [{"name": "  "}, {"height_cm": 20}, {"handicap": 99}])
    def test_rejects_invalid_values(self, kwargs):
        args = {"name": "Owen", "handedness": Handedness.RIGHT} | kwargs
        with pytest.raises(ValueError):
            ProfileDraft(**args)


class TestSmoothing:
    def test_short_gaps_are_filled_and_long_gaps_are_not(self):
        values = np.stack([np.arange(100.0), np.zeros(100)], axis=1)
        values[10:12] = np.nan   # 2 frames: filled
        values[50:90] = np.nan   # 40 frames at 120 fps: too long
        filled = fill_gaps(track_of(values))
        assert filled.positions[11, 0, 0] == pytest.approx(11.0)
        assert filled.visibilities[11, 0] < 1.0  # interpolated, so less trusted
        assert np.isnan(filled.positions[70, 0, 0])

    def test_smoothing_removes_jitter(self):
        rng = np.random.default_rng(0)
        t = np.arange(240) / 120.0
        clean_x = 100 * np.sin(2 * np.pi * 1.0 * t)
        noisy = np.stack([clean_x + rng.normal(0, 3, t.size), np.zeros(t.size)], axis=1)
        smoothed = smooth(track_of(noisy)).positions[:, 0, 0]
        assert np.std(smoothed[20:-20] - clean_x[20:-20]) < np.std(noisy[20:-20, 0] - clean_x[20:-20]) / 2

    def test_smoothing_is_zero_phase(self):
        # A sharp, lopsided pulse: a causal filter would move its peak later.
        x = np.zeros(200)
        x[90:100] = np.linspace(0, 100, 10)
        x[100:130] = np.linspace(100, 0, 30)
        smoothed = smooth(track_of(np.stack([x, np.zeros(200)], axis=1))).positions[:, 0, 0]
        assert abs(int(np.argmax(smoothed)) - 99) <= 2

    def test_missing_samples_stay_missing(self):
        values = np.stack([np.arange(50.0), np.zeros(50)], axis=1)
        values[25] = np.nan
        assert np.isnan(smooth(track_of(values)).positions[25, 0, 0])
