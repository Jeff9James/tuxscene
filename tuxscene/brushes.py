"""Brush loading and the stroke engine.

Tux Paint brush semantics, per tuxpaint.org/docs/en/html/EXTENDING.html:
  * the PNG's alpha channel is the shape;
  * greyscale pixels are drawn in the current colour, colour pixels are tinted;
  * `spacing=N` in the .dat overrides the default spacing, which is brush height / 4;
  * `frames=N` makes the brush animated (frames laid out left to right);
  * `directional` splits each frame into a 3x3 grid of compass-direction shapes;
  * `rotate` turns the brush to follow the stroke direction;
  * `chaotic` picks a random direction each time the brush is drawn.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageChops

from .assets import AssetError, list_brushes, parse_dat


@dataclass
class Brush:
    name: str
    sheet: Image.Image
    frames: int = 1
    directional: bool = False
    rotate: bool = False
    chaotic: bool = False
    random_frames: bool = False
    spacing: int | None = None
    path: Path | None = None
    _cells: list[Image.Image] = field(default_factory=list, repr=False)

    @property
    def frame_size(self) -> tuple[int, int]:
        return (self.sheet.width // self.frames, self.sheet.height)

    def frame(self, index: int) -> Image.Image:
        w, h = self.frame_size
        i = index % self.frames
        return self.sheet.crop((i * w, 0, (i + 1) * w, h))

    def direction_shape(self, frame_index: int, angle: float | None) -> Image.Image:
        """Pick one of the 9 compass shapes out of a directional brush frame."""
        frame = self.frame(frame_index)
        if angle is None:
            col, row = 1, 1  # centre shape when there is no motion
        else:
            dx, dy = math.cos(angle), math.sin(angle)
            col = int(round(dx)) + 1
            row = int(round(dy)) + 1
        cw, ch = frame.width // 3, frame.height // 3
        return frame.crop((col * cw, row * ch, (col + 1) * cw, (row + 1) * ch))

    def shape(self, frame_index: int, angle: float | None) -> Image.Image:
        img = self.direction_shape(frame_index, angle) if self.directional else self.frame(frame_index)
        if self.rotate and angle is not None:
            # Tux Paint's own rotating brush (arrow.png) is drawn pointing north, the
            # same convention its directional brushes use, so north is the brush's
            # "forward" and the art turns to follow the stroke.
            img = img.rotate(-(math.degrees(angle) + 90.0), resample=Image.BICUBIC, expand=True)
        return img


def solid_round(size: int) -> Brush:
    """Fallback brush: a filled circle, what Tux Paint's plainest round brush does."""
    size = max(1, int(size))
    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    px = img.load()
    c = (size - 1) / 2
    r = size / 2
    for y in range(size):
        for x in range(size):
            d = math.hypot(x - c, y - c)
            if d <= r:
                px[x, y] = (255, 255, 255, 255)
    return Brush(name="<solid round>", sheet=img)


def load_brush(name_or_path: str, data: Path, home: Path) -> Brush:
    """Find a brush by installed name, or load one straight from a PNG path."""
    p = Path(name_or_path).expanduser()
    if p.suffix.lower() == ".png" and p.is_file():
        path = p
    else:
        match = [b for b in list_brushes(data, home) if b["name"] == name_or_path]
        if not match:
            names = [b["name"] for b in list_brushes(data, home)][:12]
            raise AssetError(
                f"no brush named {name_or_path!r}. Installed: {', '.join(names)}"
                + (" ..." if len(names) == 12 else "")
            )
        path = Path(match[0]["path"])
    try:
        sheet = Image.open(path).convert("RGBA")
        sheet.load()
    except Exception as exc:
        raise AssetError(f"cannot read brush {path}: {exc}")
    opts = parse_dat(path.with_suffix(".dat"))
    frames = int(opts["frames"]) if str(opts.get("frames", "")).isdigit() else 1
    if frames < 1:
        frames = 1
    spacing = int(opts["spacing"]) if str(opts.get("spacing", "")).isdigit() else None
    return Brush(
        name=path.stem,
        sheet=sheet,
        frames=frames,
        directional=bool(opts.get("directional")),
        rotate=bool(opts.get("rotate")),
        chaotic=bool(opts.get("chaotic")),
        random_frames=bool(opts.get("random")),
        spacing=spacing,
        path=path,
    )


def _is_greyscale(img: Image.Image) -> bool:
    """True when every pixel has R == G == B, i.e. the brush is a mask, not a picture."""
    r, g, b = img.convert("RGB").split()
    return (ImageChops.difference(r, g).getbbox() is None
            and ImageChops.difference(r, b).getbbox() is None)


def tint_shape(img: Image.Image, color: tuple[int, int, int]) -> Image.Image:
    """Colour a greyscale mask with `color`; tint a colour brush toward it."""
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    grey = _is_greyscale(rgba)
    if grey:
        solid = Image.new("RGBA", rgba.size, (*color, 255))
        solid.putalpha(alpha)
        return solid
    rgb = rgba.convert("RGB")
    tint = Image.new("RGB", rgb.size, color)
    blended = Image.blend(rgb, tint, 0.5)
    out = blended.convert("RGBA")
    out.putalpha(alpha)
    return out


def stroke(canvas: Image.Image, brush: Brush, points: list[tuple[float, float]],
           color: tuple[int, int, int], size: int, opacity: float = 1.0,
           spacing: float | None = None, seed: int = 0) -> int:
    """Draw a stroke along a path. Returns how many brush impressions were placed."""
    if len(points) < 1:
        return 0
    rng = random.Random(seed or 1234)
    native_h = brush.frame_size[1]
    step = spacing if spacing is not None else (
        brush.spacing * (size / native_h) if brush.spacing else max(1.0, size / 4.0)
    )
    step = max(1.0, float(step))
    placed = 0
    frame_index = 0

    def place(x: float, y: float, angle: float | None) -> None:
        nonlocal placed, frame_index
        shape = brush.shape(frame_index if not brush.random_frames else rng.randrange(brush.frames), angle)
        if brush.chaotic:
            shape = brush.shape(0, rng.uniform(0, 2 * math.pi))
        scale = size / max(1, shape.height)
        w = max(1, round(shape.width * scale))
        h = max(1, round(shape.height * scale))
        img = tint_shape(shape, color).resize((w, h), Image.LANCZOS)
        if opacity < 1.0:
            a = img.getchannel("A").point(lambda v: int(v * opacity))
            img.putalpha(a)
        canvas.paste(img, (round(x - w / 2), round(y - h / 2)), img)
        placed += 1
        frame_index += 1

    if len(points) == 1:
        place(points[0][0], points[0][1], None)
        return placed

    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg == 0:
            continue
        angle = math.atan2(y1 - y0, x1 - x0)
        n = max(1, int(seg // step))
        for i in range(n + 1):
            t = i / n
            place(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, angle)
    return placed
