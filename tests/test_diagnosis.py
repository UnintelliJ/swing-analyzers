"""Faults, the drill library and the rule-based coach."""

from __future__ import annotations

import pytest

from swing.coaching.drills import DrillLibraryError, load_drill_library
from swing.coaching.rules import CoachingInput, RuleCoach
from swing.domain.body import Handedness, Joint
from swing.domain.diagnosis import BodyRegion, Direction, FaultFinding, ThresholdRule, detect_faults
from swing.domain.metrics import MetricValue
from swing.domain.records import CameraView, ShotOutcome
from swing.sports.golf.module import GolfModule
from swing.sports.golf.phases import GolfPhase

GOLF = GolfModule()
FAULTS = {f.key: f for f in GOLF.fault_definitions()}
METRICS = {m.key: m for m in GOLF.metric_definitions()}


def values(**kwargs: float | tuple[float, float]) -> dict[str, MetricValue]:
    """metric_key=value or metric_key=(value, confidence)."""
    out = {}
    for key, v in kwargs.items():
        value, confidence = v if isinstance(v, tuple) else (v, 0.9)
        out[key] = MetricValue(key, value, confidence)
    return out


def coach() -> RuleCoach:
    return RuleCoach(GOLF.fault_definitions(), GOLF.metric_definitions(), GOLF.drill_library())


def coaching_input(metrics, outcome=None, fps=240.0, view=CameraView.DTL, **overrides) -> CoachingInput:
    findings = detect_faults(GOLF.fault_definitions(), metrics, view)
    args = {"findings": findings, "metrics": metrics, "outcome": outcome, "fps": fps, "height_known": True,
            "phase_confidence": 0.9, "view_label": view.label, "view_detected": False}
    return CoachingInput(**(args | overrides))


class TestThresholdRule:
    def test_scores_from_onset_to_severe(self):
        rule = ThresholdRule("x", Direction.ABOVE, onset=4, severe=10)
        assert rule.score(4) is None  # exactly at onset isn't a fault
        assert rule.score(4.01) == pytest.approx(0.4, abs=0.01)
        assert rule.score(7) == pytest.approx(0.7)
        assert rule.score(50) == 1.0

    def test_below_rules_mirror(self):
        rule = ThresholdRule("x", Direction.BELOW, onset=30, severe=20)
        assert rule.score(31) is None
        assert rule.score(25) == pytest.approx(0.7)

    def test_rejects_backwards_thresholds(self):
        with pytest.raises(ValueError):
            ThresholdRule("x", Direction.ABOVE, onset=10, severe=4)


class TestDetectFaults:
    def test_finds_early_extension_and_reports_evidence(self):
        findings = detect_faults(GOLF.fault_definitions(), values(hip_depth_p1_p7=8.0), CameraView.DTL)
        assert [f.key for f in findings] == ["early_extension"]
        assert findings[0].evidence[0].metric_key == "hip_depth_p1_p7"

    def test_faults_for_the_other_view_are_skipped(self):
        # Face-on metrics present, but the swing was filmed down the line.
        assert detect_faults(GOLF.fault_definitions(), values(pelvis_sway_p1_p4=20.0), CameraView.DTL) == ()

    def test_unreliable_metrics_dont_fire(self):
        metrics = values(hip_depth_p1_p7=(9.0, 0.1))
        assert detect_faults(GOLF.fault_definitions(), metrics, CameraView.DTL) == ()

    def test_worst_rule_sets_severity(self):
        metrics = values(spine_angle_change_p1_p7=-11.0, spine_angle_change_p1_p4=-14.0)
        (finding,) = detect_faults(GOLF.fault_definitions(), metrics, CameraView.DTL)
        assert finding.key == "loss_of_posture"
        assert finding.severity.value == "severe"
        assert len(finding.evidence) == 2

    def test_typical_values_produce_no_faults(self):
        typical = {k: (m.typical.low + m.typical.high) / 2 for k, m in METRICS.items() if m.typical}
        metrics = values(**typical)
        for view in CameraView:
            assert detect_faults(GOLF.fault_definitions(), metrics, view) == (), view


class TestGolfCatalogue:
    def test_every_fault_points_at_real_metrics_drills_and_phases(self):
        drills = GOLF.drill_library()
        phase_keys = {p.value for p in GolfPhase}
        for fault in FAULTS.values():
            assert fault.phase in phase_keys, fault.key
            assert all(d in drills for d in fault.drills), fault.key
            for rule in fault.rules:
                metric = METRICS[rule.metric_key]
                assert fault.views <= metric.views, (fault.key, rule.metric_key)

    def test_every_drill_is_recommended_by_some_fault(self):
        used = {d for f in FAULTS.values() for d in f.drills}
        assert {d.key for d in GOLF.drill_library().all()} == used

    def test_onsets_sit_outside_the_typical_range(self):
        for fault in FAULTS.values():
            for rule in fault.rules:
                typical = METRICS[rule.metric_key].typical
                if typical is None:
                    continue
                if rule.direction is Direction.ABOVE:
                    assert rule.onset >= typical.high, (fault.key, rule)
                else:
                    assert rule.onset <= typical.low, (fault.key, rule)


class TestBodyRegion:
    def test_lead_arm_follows_handedness(self):
        assert Joint.LEFT_ELBOW in BodyRegion.LEAD_ARM.joints(Handedness.RIGHT)
        assert Joint.RIGHT_ELBOW in BodyRegion.LEAD_ARM.joints(Handedness.LEFT)


class TestDrillLoader:
    def test_reports_the_drill_and_missing_field(self, tmp_path):
        bad = tmp_path / "drills.toml"
        bad.write_text('[broken]\nname = "X"\nsummary = "Y"\n')
        with pytest.raises(DrillLibraryError, match="broken: missing steps"):
            load_drill_library(bad)

    def test_rejects_unknown_setting(self, tmp_path):
        bad = tmp_path / "drills.toml"
        bad.write_text('[d]\nname="X"\nsummary="Y"\nsteps=["a"]\nfeel="f"\nsuccess="s"\nreps="1"\nsetting="moon"\n')
        with pytest.raises(DrillLibraryError, match="d:"):
            load_drill_library(bad)


class TestRuleCoach:
    def test_upstream_fault_is_the_priority(self):
        # Mild early extension (pivot, priority 3) vs. a similar over-the-top (priority 2).
        report = coach().report(coaching_input(values(hip_depth_p1_p7=6.0, hand_path_p2_p6=5.0)))
        assert report.priority_fault == "early_extension"
        assert "early extension" in report.headline

    def test_tagged_ball_flight_can_change_the_priority(self):
        # Unboosted: early extension 0.95 vs over the top 0.89. A tagged slice boosts the latter x1.4.
        metrics = values(hip_depth_p1_p7=6.0, hand_path_p2_p6=6.0)
        assert coach().report(coaching_input(metrics)).priority_fault == "early_extension"
        sliced = coach().report(coaching_input(metrics, outcome=ShotOutcome.SLICE))
        assert sliced.priority_fault == "over_the_top"
        assert "slice you tagged" in sliced.priority_reason

    def test_low_confidence_findings_are_not_the_priority(self):
        report = coach().report(coaching_input(values(hip_depth_p1_p7=(9.0, 0.3))))
        assert report.priority_fault is None
        assert "none measured confidently" in report.headline

    def test_drills_are_unique_and_capped(self):
        metrics = values(hip_depth_p1_p7=9.0, spine_angle_change_p1_p7=-16.0, head_depth_p1_p7=9.0,
                         hand_path_p2_p6=9.0, spine_angle_p1=22.0)
        report = coach().report(coaching_input(metrics))
        keys = [d.drill_key for d in report.drills]
        assert len(keys) == len(set(keys)) <= 4
        assert report.drills[0].fault_key == report.priority_fault

    def test_strengths_skip_flagged_and_unreliable_metrics(self):
        metrics = values(hip_depth_p1_p7=8.0, spine_angle_p1=40.0, head_rise_p1_p7=(-1.0, 0.3))
        strengths = coach().report(coaching_input(metrics)).strengths
        assert any("Forward bend at address" in s for s in strengths)
        assert not any("Hips toward ball" in s or "Head height" in s for s in strengths)

    def test_caveats_explain_low_fps_and_missing_height(self):
        report = coach().report(coaching_input(values(), fps=30.0, height_known=False))
        text = " ".join(report.caveats)
        assert "30 fps" in text and "175 cm" in text

    def test_values_round_like_the_browser(self):
        from swing.coaching.rules import format_value
        from swing.domain.metrics import Unit
        assert format_value(24.5, Unit.DEGREES) == "25°"
        assert format_value(4.25, Unit.CM) == "+4.3 cm"

    def test_ranking_is_deterministic(self):
        findings = (FaultFinding("tempo_off", 0.5, 0.9, ()), FaultFinding("sway", 0.5, 0.9, ()))
        assert [f.key for f in coach().rank(findings, None)] == ["sway", "tempo_off"]
