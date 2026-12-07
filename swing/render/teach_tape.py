"""Teach tape: a short, phone-friendly MP4 explaining one swing.

Title card -> the swing at real speed -> slow-motion replay -> freeze on the
thing to fix (body parts ringed, guide lines, caption) -> one card per drill
-> next-session plan. Portrait in, portrait out, so it plays full-screen in
Messages or WhatsApp.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

from swing.domain.body import Joint
from swing.domain.diagnosis import Guide
from swing.render.frames import SwingFootage, annotate, read_frames
from swing.render.overlay import draw_focus, draw_guides, draw_marker, lead_foot_shift
from swing.render.text import Canvas, font

OUT_FPS = 30
SLOW_FACTOR = 4          # replay at 1/4 real speed
MAX_SLOW_S = 10.0        # cap the replay's length
TITLE_S, FREEZE_S, OBSERVATION_S, DRILL_S, END_S = 3.0, 4.5, 3.0, 6.0, 4.0
ACCENT = (74, 222, 128)   # RGB, app green
MUTED = (190, 200, 194)
WARM = (251, 191, 36)


@dataclass(frozen=True)
class Marker:
    x: float  # normalized
    y: float
    text: str


@dataclass(frozen=True)
class TapeFocus:
    title: str
    summary: str
    evidence: tuple[str, ...]
    phase: str | None
    joints: tuple[Joint, ...] = ()
    guides: frozenset[Guide] = frozenset()
    markers: tuple[Marker, ...] = ()


@dataclass(frozen=True)
class TapeDrill:
    name: str
    detail: str            # "At the range · 15 balls"
    steps: tuple[str, ...]
    feel: str


@dataclass(frozen=True)
class TapeObservation:
    phase: str
    text: str
    marker: Marker


@dataclass(frozen=True)
class TapeContent:
    golfer: str
    subtitle: str          # "Nov 18, 2026 · 7 iron · Down the line"
    headline: str
    source_label: str      # "Claude's analysis" / "Rule-based analysis"
    focus: TapeFocus | None
    drills: tuple[TapeDrill, ...]
    plan: tuple[str, ...]
    observations: tuple[TapeObservation, ...] = field(default=())


@dataclass(frozen=True)
class TapeInfo:
    path: Path
    duration_s: float
    size_bytes: int


def render_teach_tape(footage: SwingFootage, real_fps: float, content: TapeContent, out_path: Path) -> TapeInfo:
    """Render the tape to out_path (written atomically). Returns its length and size."""
    first = next((img for _, img in read_frames(footage.video_path, footage.start, footage.start + 1)), None)
    if first is None:
        raise ValueError("the swing's video can't be read")
    height, width = first.shape[:2]
    address = _frame_at(footage, footage.phases.get("P1", footage.start))
    backdrop = _backdrop(address if address is not None else first)
    s = width / 720  # type scale

    out_path.parent.mkdir(parents=True, exist_ok=True)
    partial = out_path.with_name(out_path.stem + ".partial.mp4")
    writer = imageio_ffmpeg.write_frames(
        str(partial), (width, height), pix_fmt_in="bgr24", fps=OUT_FPS, codec="libx264", macro_block_size=2,
        output_params=["-crf", "23", "-preset", "veryfast", "-movflags", "+faststart"],
    )
    writer.send(None)
    count = 0

    def emit(image: np.ndarray, seconds: float | None = None) -> None:
        nonlocal count
        data = np.ascontiguousarray(image).tobytes()
        for _ in range(1 if seconds is None else max(1, int(seconds * OUT_FPS))):
            writer.send(data)
            count += 1

    try:
        emit(_title_card(backdrop, content, s), TITLE_S)
        for image in _swing_segment(footage, real_fps, speed=1.0, caption="Real speed", s=s):
            emit(image)
        for image in _swing_segment(footage, real_fps, speed=1 / SLOW_FACTOR, caption="Slow motion ¼×", s=s):
            emit(image)
        if content.focus is not None:
            emit(_focus_frame(footage, content.focus, s), FREEZE_S)
        for number, observation in enumerate(content.observations, start=1):
            emit(_observation_frame(footage, observation, number, s), OBSERVATION_S)
        for index, drill in enumerate(content.drills, start=1):
            emit(_drill_card(backdrop, drill, index, len(content.drills), s), DRILL_S)
        emit(_end_card(backdrop, content, s), END_S)
    finally:
        writer.close()
    os.replace(partial, out_path)
    return TapeInfo(out_path, count / OUT_FPS, out_path.stat().st_size)


# --- segments ----------------------------------------------------------------------


def _swing_segment(footage: SwingFootage, real_fps: float, speed: float, caption: str,
                   s: float) -> Iterator[np.ndarray]:
    """The swing from just before address to the finish, at `speed` x real time."""
    start = max(footage.start, footage.phases.get("P1", footage.start) - int(0.25 * real_fps))
    end = min(footage.end, footage.phases.get("P10", footage.end - 1) + int(0.4 * real_fps) + 1)
    step = real_fps * speed / OUT_FPS  # source frames per output frame
    if (end - start) / step / OUT_FPS > MAX_SLOW_S:
        step = (end - start) / (MAX_SLOW_S * OUT_FPS)
    position = float(start)
    for index, image in read_frames(footage.video_path, start, end):
        drawn = None
        while position < index + 1 and position < end:
            if drawn is None:
                drawn = _caption(annotate(footage, index, image.copy()), caption, s)
            yield drawn
            position += step


def _focus_frame(footage: SwingFootage, focus: TapeFocus, s: float) -> np.ndarray:
    frame = footage.phases.get(focus.phase or "", footage.phases.get("P7", footage.start))
    image = _frame_at(footage, frame)
    assert image is not None
    image = annotate(footage, frame, image)
    pose = footage.pose(frame)
    address = footage.phases.get("P1")
    if focus.guides and address is not None:
        p2 = footage.phases.get("P2")
        draw_guides(image, focus.guides, footage.pose(address), footage.pose(p2) if p2 is not None else None,
                    lead_foot_shift(footage.handedness, footage.pose(address), pose), footage.handedness)
    draw_focus(image, pose, focus.joints)
    for i, marker in enumerate(focus.markers, start=1):
        draw_marker(image, marker.x, marker.y, i)
    lines = [focus.summary, *focus.evidence, *(f"{i}. {m.text}" for i, m in enumerate(focus.markers, start=1))]
    return _panel(image, "WORK ON THIS", focus.title, lines, s)


def _observation_frame(footage: SwingFootage, observation: TapeObservation, number: int, s: float) -> np.ndarray:
    frame = footage.phases.get(observation.phase, footage.start)
    image = _frame_at(footage, frame)
    assert image is not None
    image = annotate(footage, frame, image)
    draw_marker(image, observation.marker.x, observation.marker.y, number)
    return _panel(image, f"ALSO NOTICED · {observation.phase}", observation.text, [], s)


# --- cards ----------------------------------------------------------------------


def _title_card(backdrop: np.ndarray, content: TapeContent, s: float) -> np.ndarray:
    canvas = Canvas(backdrop.copy())
    w, h = canvas.size
    margin = 56 * s
    y = h * 0.30
    canvas.text((margin, y), "TEACH TAPE", int(26 * s), ACCENT, weight="bold")
    y = canvas.text((margin, y + 44 * s), content.golfer, int(64 * s), weight="bold", max_width=int(w - 2 * margin))
    y = canvas.text((margin, y + 6 * s), content.subtitle, int(26 * s), MUTED, max_width=int(w - 2 * margin))
    if content.focus is not None:
        canvas.text((margin, y + 60 * s), "MAIN THING TO WORK ON", int(22 * s), WARM, weight="bold")
        y = canvas.text((margin, y + 96 * s), content.focus.title, int(44 * s), weight="bold",
                        max_width=int(w - 2 * margin))
    canvas.text((margin, y + 30 * s), content.headline, int(28 * s), MUTED, max_width=int(w - 2 * margin))
    canvas.text((margin, h - 90 * s), content.source_label, int(22 * s), MUTED)
    return canvas.bgr()


def _drill_card(backdrop: np.ndarray, drill: TapeDrill, index: int, total: int, s: float) -> np.ndarray:
    canvas = Canvas(backdrop.copy())
    w, _ = canvas.size
    margin, width = 56 * s, int(w - 112 * s)
    y = 150 * s
    canvas.text((margin, y), f"DRILL {index} OF {total}", int(24 * s), ACCENT, weight="bold")
    y = canvas.text((margin, y + 44 * s), drill.name, int(50 * s), weight="bold", max_width=width)
    y = canvas.text((margin, y + 4 * s), drill.detail, int(25 * s), MUTED, max_width=width)
    y += 36 * s
    for number, step in enumerate(drill.steps[:5], start=1):
        canvas.text((margin, y), f"{number}", int(30 * s), ACCENT, weight="bold")
        y = canvas.text((margin + 44 * s, y), step, int(28 * s), max_width=int(width - 44 * s)) + 14 * s
    if drill.feel:
        y += 20 * s
        canvas.text((margin, y), "FEEL", int(22 * s), WARM, weight="bold")
        canvas.text((margin, y + 34 * s), drill.feel, int(28 * s), max_width=width)
    return canvas.bgr()


def _end_card(backdrop: np.ndarray, content: TapeContent, s: float) -> np.ndarray:
    canvas = Canvas(backdrop.copy())
    w, h = canvas.size
    margin, width = 56 * s, int(w - 112 * s)
    y = h * 0.22
    canvas.text((margin, y), "NEXT SESSION", int(24 * s), ACCENT, weight="bold")
    y += 56 * s
    for item in content.plan[:5]:
        canvas.text((margin, y), "•", int(30 * s), ACCENT, weight="bold")
        y = canvas.text((margin + 34 * s, y), item, int(29 * s), max_width=int(width - 34 * s)) + 18 * s
    canvas.text((margin, h - 90 * s), "Made with Swing Analyzers", int(22 * s), MUTED)
    return canvas.bgr()


# --- helpers ------------------------------------------------------------------------


def _panel(image: np.ndarray, eyebrow: str, title: str, lines: list[str], s: float) -> np.ndarray:
    """A caption panel across the bottom of a frame."""
    canvas = Canvas(image)
    w, h = canvas.size
    margin, width = 32 * s, int(w - 64 * s - 40 * s)
    body = [line for line in lines if line]
    height = (40 * s + canvas.measure(title, int(36 * s), "bold", width)
              + sum(canvas.measure(line, int(25 * s), max_width=width) + 8 * s for line in body) + 36 * s)
    top = h - margin - height
    canvas.box((margin, top, w - margin, h - margin), (10, 15, 12, 215), radius=int(22 * s))
    x, y = margin + 20 * s, top + 18 * s
    canvas.text((x, y), eyebrow, int(20 * s), WARM, weight="bold")
    y = canvas.text((x, y + 30 * s), title, int(36 * s), weight="bold", max_width=width)
    for line in body:
        y = canvas.text((x, y + 4 * s), line, int(25 * s), (230, 236, 232), max_width=width) + 4 * s
    return canvas.bgr()


def _caption(image: np.ndarray, text: str, s: float) -> np.ndarray:
    canvas = Canvas(image)
    w, h = canvas.size
    size = int(24 * s)
    width = font(size, "bold").getlength(text) + 36 * s
    canvas.box(((w - width) / 2, h - 80 * s, (w + width) / 2, h - 80 * s + size * 1.9), (10, 15, 12, 200),
               radius=int(16 * s))
    canvas.text(((w - width) / 2 + 18 * s, h - 80 * s + size * 0.35), text, size, weight="bold")
    return canvas.bgr()


def _frame_at(footage: SwingFootage, index: int) -> np.ndarray | None:
    return next((img for _, img in read_frames(footage.video_path, index, index + 1)), None)


def _backdrop(image: np.ndarray) -> np.ndarray:
    """A dark, blurred version of the address frame for text cards."""
    blurred = cv2.GaussianBlur(image, (0, 0), sigmaX=max(image.shape[:2]) / 40)
    return (blurred * 0.28).astype(np.uint8)
