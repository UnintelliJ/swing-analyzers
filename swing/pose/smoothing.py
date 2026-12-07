"""Cleaning raw pose tracks: fill short dropouts, then remove jitter.

Analysis is offline, so smoothing is zero-phase (non-causal): it doesn't
shift events in time. A causal filter would make impact look late.
"""

from __future__ import annotations

import numpy as np

from swing.analysis.geometry import centered_convolve, true_runs
from swing.domain.pose import PoseTrack

# A Gaussian with standard deviation sigma has a -3 dB cutoff at
# 0.1325 / sigma Hz. 10 Hz keeps the downswing's sharp acceleration while
# removing frame-to-frame jitter.
DEFAULT_CUTOFF_HZ = 10.0
DEFAULT_MAX_GAP_S = 0.12
_GAUSS_3DB = 0.1325


def fill_gaps(track: PoseTrack, max_gap_s: float = DEFAULT_MAX_GAP_S) -> PoseTrack:
    """Linearly interpolate dropouts no longer than max_gap_s.

    Only gaps with valid samples on both sides are filled. Filled samples
    get half the visibility of their weaker neighbour, so confidence still
    reflects that the model didn't actually see the joint.
    """
    max_gap = max(1, track.seconds_to_frames(max_gap_s))
    xy = np.array(track.positions)
    vis = np.array(track.visibilities)
    frames, joints, _ = xy.shape
    for j in range(joints):
        missing = np.isnan(xy[:, j, 0])
        if not missing.any() or missing.all():
            continue
        for start, stop in true_runs(missing):
            if start == 0 or stop == frames or stop - start > max_gap:
                continue
            before, after = start - 1, stop
            weights = (np.arange(start, stop) - before) / (after - before)
            xy[start:stop, j] = (1 - weights)[:, None] * xy[before, j] + weights[:, None] * xy[after, j]
            vis[start:stop, j] = 0.5 * min(vis[before, j], vis[after, j])
    return track.with_data(xy, vis)


def smooth(track: PoseTrack, cutoff_hz: float = DEFAULT_CUTOFF_HZ) -> PoseTrack:
    """Zero-phase Gaussian low-pass of every joint coordinate.

    NaN samples are ignored (normalized convolution) and stay NaN.
    At low frame rates where the kernel would be under half a frame wide,
    the track is returned unchanged.
    """
    if cutoff_hz <= 0:
        raise ValueError("cutoff_hz must be positive")
    sigma = _GAUSS_3DB * track.fps / cutoff_hz
    if sigma < 0.5:
        return track
    radius = int(np.ceil(3 * sigma))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
    kernel /= kernel.sum()

    xy = np.array(track.positions, dtype=np.float64)
    frames = xy.shape[0]
    flat = xy.reshape(frames, -1)
    valid = ~np.isnan(flat)
    filled = np.where(valid, flat, 0.0)
    out = np.full_like(flat, np.nan)
    for column in range(flat.shape[1]):
        weight = centered_convolve(valid[:, column].astype(np.float64), kernel)
        total = centered_convolve(filled[:, column], kernel)
        ok = valid[:, column] & (weight > 1e-6)
        out[ok, column] = total[ok] / weight[ok]
    return track.with_data(out.reshape(xy.shape))


def clean(track: PoseTrack) -> PoseTrack:
    """The standard cleanup applied before any analysis."""
    return smooth(fill_gaps(track))

