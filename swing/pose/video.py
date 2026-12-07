"""Turning uploaded phone videos into something we can analyze and play."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

from swing.domain.pose import FrameSize
from swing.domain.records import VideoInfo

# Pose models run at ~256 px internally, so more resolution only costs disk
# and decode time. 1280 on the long side keeps the viewer sharp.
MAX_LONG_SIDE = 1280
_FFMPEG_TIMEOUT_S = 900


class VideoError(Exception):
    """The video couldn't be decoded, encoded or read."""


def normalize_video(source: Path, destination: Path) -> None:
    """Re-encode a video into a browser-friendly, analysis-friendly MP4.

    The output is H.264 with constant frame rate (so frame i is at i / fps),
    rotation applied, the long side capped at MAX_LONG_SIDE, short keyframe
    spacing for fast frame stepping in the browser, and no audio.

    Writes to a temporary file and renames it, so a crash never leaves a
    half-written video at `destination`.

    Raises:
        VideoError: if ffmpeg fails.
    """
    filters = [
        f"scale=w='if(gte(iw,ih),trunc(min({MAX_LONG_SIDE},iw)/2)*2,-2)'"
        f":h='if(gte(iw,ih),-2,trunc(min({MAX_LONG_SIDE},ih)/2)*2)'"
    ]
    if is_hdr(source):
        # iPhones film 10-bit HDR (HLG). Without tone mapping the 8-bit
        # browser copy looks grey and washed out.
        filters.append(_HDR_TO_SDR)
    partial = destination.with_name(destination.stem + ".partial.mp4")
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y", "-v", "error",
        "-i", str(source),
        "-map", "0:v:0", "-an",
        # Phone videos carry GPS location and device info; keep none of it.
        "-map_metadata", "-1",
        "-vf", ",".join(filters),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-g", "10",
        "-fps_mode", "cfr",
        "-movflags", "+faststart",
        str(partial),
    ]  # list form, no shell: the filename can't inject anything
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=_FFMPEG_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        partial.unlink(missing_ok=True)
        raise VideoError("video conversion timed out") from exc
    if result.returncode != 0:
        partial.unlink(missing_ok=True)
        detail = result.stderr.strip().splitlines()[-3:] if result.stderr else []
        raise VideoError("could not read this video: " + " | ".join(detail))
    os.replace(partial, destination)


_HDR_TO_SDR = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)
_HDR_TRANSFERS = ("arib-std-b67", "smpte2084")


def is_hdr(source: Path) -> bool:
    """True if the first video stream uses an HDR transfer (HLG or PQ)."""
    result = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(source)],
        capture_output=True, text=True, timeout=60,
    )  # exits non-zero (no output file given); the stream info is on stderr
    for line in result.stderr.splitlines():
        if "Video:" in line:
            return any(transfer in line for transfer in _HDR_TRANSFERS)
    return False


class OpenCvVideo:
    """Reads frames from a (normalized) video file. Implements VideoSource."""

    def __init__(self, path: Path) -> None:
        """Raises VideoError if the file can't be opened or has no frames."""
        capture = cv2.VideoCapture(str(path))
        try:
            if not capture.isOpened():
                raise VideoError(f"cannot open {path.name}")
            fps = float(capture.get(cv2.CAP_PROP_FPS))
            width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
            count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        finally:
            capture.release()
        if not fps > 0 or count <= 0 or width <= 0 or height <= 0:
            raise VideoError(f"{path.name} has no readable frames")
        self._path = path
        self._fps = fps
        self._size = FrameSize(width, height)
        self._count_hint = count

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def frame_size(self) -> FrameSize:
        return self._size

    @property
    def frame_count_hint(self) -> int:
        """Container's frame count; can be off by a frame or two."""
        return self._count_hint

    def info(self) -> VideoInfo:
        return VideoInfo(self._fps, self._count_hint, self._size.width, self._size.height)

    def frames(self) -> Iterator[np.ndarray]:
        """Yield every frame as an RGB uint8 array, in order."""
        capture = cv2.VideoCapture(str(self._path))
        try:
            while True:
                ok, bgr = capture.read()
                if not ok:
                    return
                yield cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        finally:
            capture.release()

    def read_frame(self, index: int) -> np.ndarray:
        """One frame as BGR (OpenCV's native order). Raises VideoError if out of range."""
        capture = cv2.VideoCapture(str(self._path))
        try:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, bgr = capture.read()
        finally:
            capture.release()
        if not ok:
            raise VideoError(f"frame {index} is out of range")
        return bgr
