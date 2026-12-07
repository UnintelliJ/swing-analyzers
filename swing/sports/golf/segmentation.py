"""Finding the swings inside a longer recording (auto-split)."""

from __future__ import annotations

import numpy as np

from swing.analysis.geometry import true_runs
from swing.sports.golf.signals import GolfSignals, SwingWindow

# A full swing moves the hands far faster than waggles, practice
# rehearsals or walking. In shin lengths per second (~0.45 m per shin).
SWING_PEAK_SPEED = 5.0
# Bursts closer than this are one movement (downswing + follow-through).
MERGE_GAP_S = 0.4
# Two real swings are never closer than this.
MIN_SEPARATION_S = 2.0
# How far a swing can extend either side of its fastest moment.
REACH_BEFORE_S = 3.5
REACH_AFTER_S = 3.0
TOP_SEARCH_S = 1.6


def find_swing_windows(signals: GolfSignals) -> list[SwingWindow]:
    """Windows around each full swing, in time order.

    A candidate is a burst of fast hand movement; it counts as a full swing
    only if the hands were above the shoulders shortly before it (the top
    of the backswing). That filters out chips, waggles and walking.
    """
    fps = signals.fps
    speed = np.nan_to_num(signals.hand_speed, nan=0.0)
    fast = speed >= SWING_PEAK_SPEED
    bursts = _merge_runs(true_runs(fast), gap=int(MERGE_GAP_S * fps))

    peaks: list[int] = []
    for start, stop in bursts:
        peak = start + int(np.argmax(speed[start:stop]))
        if _reached_top(signals, peak):
            peaks.append(peak)

    # Keep the strongest peak when two are implausibly close.
    accepted: list[int] = []
    for peak in sorted(peaks, key=lambda p: -speed[p]):
        if all(abs(peak - other) >= MIN_SEPARATION_S * fps for other in accepted):
            accepted.append(peak)
    accepted.sort()

    windows = []
    last = signals.frame_count
    for i, peak in enumerate(accepted):
        start = max(0, peak - int(REACH_BEFORE_S * fps))
        end = min(last, peak + int(REACH_AFTER_S * fps) + 1)
        if i > 0:
            start = max(start, (accepted[i - 1] + peak) // 2)
        if i + 1 < len(accepted):
            end = min(end, (peak + accepted[i + 1]) // 2)
        windows.append(SwingWindow(start, peak, end))
    return windows


def _reached_top(signals: GolfSignals, peak: int) -> bool:
    lo = max(0, peak - int(TOP_SEARCH_S * signals.fps))
    above = signals.hands[lo : peak + 1, 1] < signals.shoulders_y[lo : peak + 1]
    return bool(np.any(above))


def _merge_runs(runs: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, stop in runs:
        if merged and start - merged[-1][1] <= gap:
            merged[-1] = (merged[-1][0], stop)
        else:
            merged.append((start, stop))
    return merged
