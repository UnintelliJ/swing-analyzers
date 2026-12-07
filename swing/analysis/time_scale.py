"""Detecting slow-motion videos that were exported at normal speed.

A phone shoots slo-mo at 120 or 240 fps, but sharing it usually renders a
30 or 60 fps file in which every real frame is shown for longer: the swing
plays 4x or 8x slower and the file carries no trace of that. Analyzed as-is,
a 0.3 s downswing looks like 1.2 s and every timing metric is wrong.

The movement itself gives it away: a full golf downswing takes ~0.2-0.45 s
for virtually everyone. So we analyze the clip at its own frame rate and at
each real slo-mo rate (120/240/480 fps), and keep whichever makes the swing
look like a human swing. Normal speed wins unless it's clearly implausible
and another rate is clearly better.
"""

from __future__ import annotations

from dataclasses import dataclass

from swing.domain.pose import PoseTrack
from swing.pose.smoothing import clean
from swing.sports.base import AnalysisError, AthleteContext, RecordingAnalysis, SportModule

# Real capture rates phones offer for slo-mo.
SLOW_MO_FPS = (120.0, 240.0, 480.0)
# Files above this are native high-frame-rate recordings, already real time.
MAX_EXPORT_FPS = 65.0
# A 2x slow-down (120 fps saved at 60 fps) times out exactly like a slow
# swinger filmed at a real 60 fps, which is common, so timing can't tell
# them apart. From 3x up there's no overlap: nobody's full downswing takes
# a second or more. Smaller slow-downs are left to the user to set.
MIN_AUTO_FACTOR = 3.0
# Normal speed is kept when its timing is at least this plausible.
ACCEPT_NORMAL = 0.45
# A slo-mo reading must be at least this plausible, and this much better
# than normal speed, before we believe the video was slowed down.
MIN_SLOW_MO = 0.4
MIN_IMPROVEMENT = 0.25


@dataclass(frozen=True)
class TimedAnalysis:
    analysis: RecordingAnalysis
    slowmo_factor: float  # real fps / file fps; 1.0 = real time
    plausibility: float   # how human the swing timing looks, 0-1


def analyze_with_time_scale(module: SportModule, raw: PoseTrack, athlete: AthleteContext) -> TimedAnalysis:
    """Analyze `raw` (at its file fps), detecting a slowed-down export.

    Raises:
        AnalysisError: if no reading of the clip finds a swing.
    """
    base, base_error = _try(module, raw, athlete)
    base_score = module.timing_plausibility(base, raw.fps) if base else 0.0
    if raw.fps > MAX_EXPORT_FPS or (base is not None and base_score >= ACCEPT_NORMAL):
        if base is None:
            raise base_error  # type: ignore[misc]
        return TimedAnalysis(base, 1.0, base_score)

    best: TimedAnalysis | None = None
    for real_fps in SLOW_MO_FPS:
        factor = real_fps / raw.fps
        if factor < MIN_AUTO_FACTOR:
            continue
        candidate, _ = _try(module, raw.with_fps(real_fps), athlete)
        if candidate is None:
            continue
        score = module.timing_plausibility(candidate, real_fps)
        if best is None or score > best.plausibility:
            best = TimedAnalysis(candidate, factor, score)

    if best is not None and best.plausibility >= MIN_SLOW_MO and best.plausibility >= base_score + MIN_IMPROVEMENT:
        return best
    if base is not None:
        return TimedAnalysis(base, 1.0, base_score)
    raise base_error  # type: ignore[misc]


def _try(module: SportModule, track: PoseTrack, athlete: AthleteContext) -> tuple[RecordingAnalysis | None,
                                                                                  AnalysisError | None]:
    try:
        return module.analyze(clean(track), athlete), None
    except AnalysisError as exc:
        return None, exc
