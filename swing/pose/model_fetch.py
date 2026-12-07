"""Download the MediaPipe pose model (not committed: ~30 MB binary)."""

from __future__ import annotations

import os
import urllib.request
from pathlib import Path

# Google's official MediaPipe model bucket, as linked from the Pose
# Landmarker docs. "heavy" is the most accurate of the three variants.
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task"
)
_MIN_BYTES = 1_000_000  # anything smaller is an error page, not a model


def fetch_model(destination: Path, url: str = MODEL_URL) -> Path:
    """Download the model to destination unless it's already there.

    Writes to a temp file and renames, so an interrupted download never
    leaves a truncated model behind.

    Raises:
        OSError: on network or disk errors, or if the download is too small.
    """
    if destination.is_file() and destination.stat().st_size >= _MIN_BYTES:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".partial")
    with urllib.request.urlopen(url, timeout=60) as response, open(partial, "wb") as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    if partial.stat().st_size < _MIN_BYTES:
        partial.unlink()
        raise OSError(f"download from {url} was too small to be a model")
    os.replace(partial, destination)
    return destination
