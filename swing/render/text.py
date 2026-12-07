"""Text on frames with real fonts (OpenCV's built-in fonts can't draw °, × or –)."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# macOS ships Avenir Next; elsewhere fall back to Pillow's bundled font.
_SYSTEM_FONTS = {
    "regular": [Path("/System/Library/Fonts/Avenir Next.ttc")],
    "bold": [Path("/System/Library/Fonts/Avenir Next.ttc")],
}
_TTC_INDEX = {"regular": 7, "bold": 0}  # Avenir Next: 0 = Bold, 7 = Regular

Color = tuple[int, int, int]  # RGB


@cache
def font(size: int, weight: str = "regular") -> ImageFont.FreeTypeFont:
    for path in _SYSTEM_FONTS.get(weight, []):
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size, index=_TTC_INDEX[weight])
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def wrap(text: str, typeface: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """Greedy word wrap to fit max_width pixels."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}".strip()
            if typeface.getlength(candidate) <= max_width or not line:
                line = candidate
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


class Canvas:
    """Draw text onto a BGR frame via Pillow, then hand the frame back."""

    def __init__(self, bgr: np.ndarray) -> None:
        self._image = Image.fromarray(bgr[:, :, ::-1])
        self._draw = ImageDraw.Draw(self._image, "RGBA")

    @property
    def size(self) -> tuple[int, int]:
        return self._image.size

    def text(self, xy: tuple[float, float], text: str, size: int, color: Color = (255, 255, 255),
             weight: str = "regular", max_width: int | None = None, line_gap: float = 1.25) -> float:
        """Draw (wrapped) text; returns the y just below it."""
        typeface = font(size, weight)
        lines = wrap(text, typeface, max_width) if max_width else [text]
        x, y = xy
        for line in lines:
            self._draw.text((x, y), line, font=typeface, fill=color)
            y += size * line_gap
        return y

    def measure(self, text: str, size: int, weight: str = "regular", max_width: int | None = None,
                line_gap: float = 1.25) -> float:
        lines = wrap(text, font(size, weight), max_width) if max_width else [text]
        return len(lines) * size * line_gap

    def box(self, rect: tuple[float, float, float, float], fill: tuple[int, int, int, int], radius: int = 18) -> None:
        self._draw.rounded_rectangle(rect, radius=radius, fill=fill)

    def bgr(self) -> np.ndarray:
        return np.ascontiguousarray(np.asarray(self._image)[:, :, ::-1])
