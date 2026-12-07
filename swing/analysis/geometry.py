"""Small, pure geometry and signal helpers shared by every sport."""

from __future__ import annotations

import warnings

import numpy as np

from swing.domain.body import Joint
from swing.domain.pose import PoseTrack


def nanmean_points(track: PoseTrack, *joints: Joint) -> np.ndarray:
    """Per-frame mean of several joints, ignoring missing ones. (frames, 2)."""
    stacked = np.stack([track.xy(j) for j in joints])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)  # all-NaN frames stay NaN
        return np.nanmean(stacked, axis=0)


def mean_visibility(track: PoseTrack, joints: tuple[Joint, ...], frames: list[int]) -> float:
    """Average visibility of the joints over the given frames, in [0, 1]."""
    if not joints or not frames:
        return 0.0
    vis = track.visibilities[np.ix_(frames, [j.value for j in joints])]
    return float(np.mean(vis))


def speed(points: np.ndarray, fps: float) -> np.ndarray:
    """Magnitude of velocity per frame (units/s), central differences. (frames,)."""
    if points.shape[0] < 2:
        return np.zeros(points.shape[0])
    velocity = np.gradient(points, axis=0) * fps
    return np.linalg.norm(velocity, axis=1)


def true_runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[start, stop) index pairs of consecutive True values."""
    padded = np.concatenate(([False], mask, [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True))


def gaussian_smooth_1d(signal: np.ndarray, sigma_frames: float) -> np.ndarray:
    """Zero-phase Gaussian smoothing of a 1-D signal; NaNs are ignored and kept."""
    if sigma_frames < 0.5:
        return np.array(signal, dtype=np.float64)
    radius = int(np.ceil(3 * sigma_frames))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-0.5 * (offsets / sigma_frames) ** 2)
    valid = ~np.isnan(signal)
    weight = centered_convolve(valid.astype(np.float64), kernel)
    total = centered_convolve(np.where(valid, signal, 0.0), kernel)
    out = np.full(signal.shape, np.nan)
    ok = valid & (weight > 1e-6)
    out[ok] = total[ok] / weight[ok]
    return out


def centered_convolve(signal: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Convolution with an odd-length kernel, aligned to and as long as `signal`.

    Unlike np.convolve(mode="same"), the result always has len(signal)
    samples, even when the kernel is longer than the signal.
    """
    radius = len(kernel) // 2
    return np.convolve(signal, kernel, mode="full")[radius : radius + len(signal)]


def gaussian_smooth_points(points: np.ndarray, sigma_frames: float) -> np.ndarray:
    """gaussian_smooth_1d applied to each column of a (frames, 2) array."""
    return np.stack([gaussian_smooth_1d(points[:, k], sigma_frames) for k in range(points.shape[1])], axis=1)


def joint_angle_deg(a: np.ndarray, vertex: np.ndarray, b: np.ndarray) -> float:
    """Angle a-vertex-b in degrees, in [0, 180]. NaN if a segment has no length."""
    u, v = a - vertex, b - vertex
    norms = np.linalg.norm(u) * np.linalg.norm(v)
    if not norms > 0:
        return float("nan")
    cosine = np.clip(np.dot(u, v) / norms, -1.0, 1.0)
    return float(np.degrees(np.arccos(cosine)))


def lean_from_vertical_deg(lower: np.ndarray, upper: np.ndarray, toward_x: float) -> float:
    """Signed angle of the segment lower->upper away from straight up, in degrees.

    Positive when the upper point is displaced in the `toward_x` direction
    (+1 = image right, -1 = image left). Uses image coordinates (y down).
    """
    dx, dy = upper - lower
    return float(np.degrees(np.arctan2(toward_x * dx, -dy)))
