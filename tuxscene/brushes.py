"""Loading Tux Paint brushes, and colouring them the way Tux Paint does.

The stroke and shape engines live in engine.py, which ports Tux Paint's C.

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

    @property
    def cell_size(self) -> tuple[int, int]:
        """The size of one impression: a directional brush holds a 3x3 compass grid."""
        w, h = self.frame_size
        return (w // 3, h) if self.directional else (w, h)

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


def builtin_soft(size: int = 24) -> Brush:
    """A soft round brush, used when no Tux Paint data directory is available.

    Tux Paint's plainest soft brush is aa_round_fuzz; this is the same shape of mark
    (alpha falling off from the centre) so a scene with no brush= still reads as paint
    rather than as a hard vector dot.
    """
    size = max(3, int(size))
    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    px = img.load()
    c = (size - 1) / 2
    r = size / 2
    for y in range(size):
        for x in range(size):
            d = math.hypot(x - c, y - c) / r
            if d <= 1.0:
                a = int(round(255 * (1.0 - d) ** 0.8))
                px[x, y] = (255, 255, 255, a)
    return Brush(name="<soft round>", sheet=img)


def builtin_shape_brush() -> Brush:
    """Tux Paint's shape brush, aa_round_03: a 3x3 opaque square.

    Synthesised so a scene of shapes and solid strokes still renders on a machine with no
    Tux Paint installed, and identical to the shipped file (which is 3x3, fully opaque).
    """
    return Brush(name="<shape brush>", sheet=Image.new("RGBA", (3, 3), (255, 255, 255, 255)))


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
