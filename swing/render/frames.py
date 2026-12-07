"""Annotated still frames of a swing (for Claude and for teach tapes)."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from swing.analysis.geometry import nanmean_points
from swing.domain.body import Handedness, Joint
from swing.domain.pose import PoseTrack
from swing.render.overlay import FramePose, draw_hand_path, draw_skeleton
from swing.render.text import Canvas, font

# The positions Claude sees: enough to judge posture, plane and release.
KEY_PHASES = ("P1", "P2", "P4", "P6", "P7", "P8", "P10")
KEY_FRAME_MAX_SIDE = 768  # ~450 image tokens per portrait frame


@dataclass(frozen=True)
class SwingFootage:
    """Everything needed to draw one swing.

    `track` is the cleaned pose track of the whole recording, in the pixel
    space of the normalized video at `video_path`; `phases` and the frame
    range are recording frame indexes.
    """

    video_path: Path
    track: PoseTrack
    phases: Mapping[str, int]
    phase_labels: Mapping[str, str]
    handedness: Handedness
    start: int
    end: int  # exclusive

    def pose(self, frame: int) -> FramePose:
        return FramePose(self.track.positions[frame], self.track.visibilities[frame])

    def hands(self) -> np.ndarray:
        return nanmean_points(self.track, Joint.LEFT_WRIST, Joint.RIGHT_WRIST)

    def phase_at(self, frame: int) -> str | None:
        passed = [(f, k) for k, f in self.phases.items() if f <= frame]
        return max(passed)[1] if passed else None


@dataclass(frozen=True)
class KeyFrame:
    phase: str
    frame: int
    jpeg: bytes
    width: int
    height: int


def read_frames(video_path: Path, start: int, end: int) -> Iterator[tuple[int, np.ndarray]]:
    """(index, BGR frame) for frames [start, end) of a video."""
    capture = cv2.VideoCapture(str(video_path))
    try:
        capture.set(cv2.CAP_PROP_POS_FRAMES, start)
        for index in range(start, end):
            ok, frame = capture.read()
            if not ok:
                return
            yield index, frame
    finally:
        capture.release()


def annotate(footage: SwingFootage, frame: int, image: np.ndarray, skeleton_alpha: float = 0.85,
             label: bool = True) -> np.ndarray:
    """Skeleton, hand path since address, and the current phase name."""
    address = footage.phases.get("P1", footage.start)
    draw_hand_path(image, footage.hands(), address, frame, footage.phases.get("P4"), footage.phases.get("P7"))
    draw_skeleton(image, footage.pose(frame), footage.handedness, alpha=skeleton_alpha)
    if label:
        phase = footage.phase_at(frame)
        text = f"{phase} · {footage.phase_labels.get(phase, '')}" if phase else "Before address"
        canvas = Canvas(image)
        size = max(14, int(image.shape[0] / 34))
        width = font(size, "bold").getlength(text) + 1.6 * size
        canvas.box((size * 0.6, size * 0.6, size * 0.6 + width, size * 0.6 + size * 1.9), (10, 15, 12, 190),
                   radius=size // 2)
        canvas.text((size * 1.4, size * 0.85), text, size, weight="bold")
        image = canvas.bgr()
    return image


def render_key_frames(footage: SwingFootage, phases: tuple[str, ...] = KEY_PHASES,
                      max_side: int = KEY_FRAME_MAX_SIDE, quality: int = 85) -> list[KeyFrame]:
    """One annotated JPEG per detected phase, in phase order."""
    wanted = [(p, footage.phases[p]) for p in phases if p in footage.phases]
    frames = []
    for phase, index in wanted:
        image = next((img for _, img in read_frames(footage.video_path, index, index + 1)), None)
        if image is None:
            continue
        image = annotate(footage, index, image, skeleton_alpha=0.7)
        image = _fit(image, max_side)
        ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if ok:
            frames.append(KeyFrame(phase, index, encoded.tobytes(), image.shape[1], image.shape[0]))
    return frames


def _fit(image: np.ndarray, max_side: int) -> np.ndarray:
    h, w = image.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return image
    return cv2.resize(image, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
