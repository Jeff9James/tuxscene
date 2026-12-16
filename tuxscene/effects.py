"""Magic-tool style effects, implemented with PIL.

These are our own implementations of the operations Tux Paint's Magic tools name.
They are faithful in what they do (a blur blurs, a posterize posterizes); they are
not pixel-identical to Tux Paint's C plugins, and anything that could not be done
honestly with PIL was left out rather than approximated.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .assets import AssetError


def _params(spec: dict, defaults: dict) -> dict:
    out = dict(defaults)
    for k, v in spec.items():
        if k in ("name", "region"):
            continue
        if k not in defaults:
            raise AssetError(
                f"effect {spec.get('name')!r} does not take a {k!r} option "
                f"(accepts: {', '.join(sorted(defaults))})"
            )
        out[k] = v
    return out


def blur(img: Image.Image, spec: dict, background) -> Image.Image:
    p = _params(spec, {"radius": 2.0})
    return img.filter(ImageFilter.GaussianBlur(radius=float(p["radius"])))


def sharpen(img: Image.Image, spec: dict, background) -> Image.Image:
    p = _params(spec, {"amount": 150.0, "radius": 2.0})
    return img.filter(ImageFilter.UnsharpMask(radius=float(p["radius"]),
                                              percent=float(p["amount"]), threshold=3))


def emboss(img: Image.Image, spec: dict, background) -> Image.Image:
    _params(spec, {})
    return img.filter(ImageFilter.EMBOSS)


def blocks(img: Image.Image, spec: dict, background) -> Image.Image:
    """Pixelate into square blocks (Tux Paint's Blocks)."""
    p = _params(spec, {"size": 8})
    size = max(2, int(p["size"]))
    small = img.resize((max(1, img.width // size), max(1, img.height // size)), Image.BOX)
    return small.resize(img.size, Image.NEAREST)


def noise(img: Image.Image, spec: dict, background) -> Image.Image:
    """Add random speckle. amount is the fraction of full-scale noise, 0 to 1."""
    p = _params(spec, {"amount": 0.15, "seed": 0})
    amount = float(p["amount"])
    if not 0 <= amount <= 1:
        raise AssetError("noise amount must be between 0 and 1")
    rng = np.random.default_rng(int(p["seed"]) or None)
    arr = np.asarray(img.convert("RGB")).astype(np.int16)
    delta = rng.integers(-255 * amount, 255 * amount, size=arr.shape, dtype=np.int16)
    return Image.fromarray(np.clip(arr + delta, 0, 255).astype(np.uint8), "RGB")


def tint(img: Image.Image, spec: dict, background) -> Image.Image:
    """Pull every pixel toward one colour (Tux Paint's Tint)."""
    p = _params(spec, {"color": (255, 0, 0), "strength": 0.5})
    strength = float(p["strength"])
    if not 0 <= strength <= 1:
        raise AssetError("tint strength must be between 0 and 1")
    return Image.blend(img.convert("RGB"), Image.new("RGB", img.size, tuple(p["color"])), strength)


def silhouette(img: Image.Image, spec: dict, background) -> Image.Image:
    """Replace everything that is not the background colour with one flat colour."""
    p = _params(spec, {"color": (0, 0, 0), "tolerance": 24})
    tol = int(p["tolerance"])
    arr = np.asarray(img.convert("RGB")).astype(np.int16)
    bg = np.array(background if background else (255, 255, 255), dtype=np.int16)
    differs = np.abs(arr - bg).max(axis=2) > tol
    out = np.zeros_like(arr, dtype=np.uint8)
    out[:, :] = np.array(tuple(p["color"]), dtype=np.uint8)
    keep = np.asarray(img.convert("RGB"))
    out[~differs] = keep[~differs]
    return Image.fromarray(out, "RGB")


def lighten(img: Image.Image, spec: dict, background) -> Image.Image:
    p = _params(spec, {"amount": 1.3})
    from PIL import ImageEnhance
    return ImageEnhance.Brightness(img.convert("RGB")).enhance(float(p["amount"]))


def darken(img: Image.Image, spec: dict, background) -> Image.Image:
    p = _params(spec, {"amount": 0.7})
    from PIL import ImageEnhance
    return ImageEnhance.Brightness(img.convert("RGB")).enhance(float(p["amount"]))


def posterize(img: Image.Image, spec: dict, background) -> Image.Image:
    """Reduce each channel to a few levels (Tux Paint's Cartoon look, minus edges)."""
    p = _params(spec, {"bits": 3})
    bits = int(p["bits"])
    if not 1 <= bits <= 8:
        raise AssetError("posterize bits must be between 1 and 8")
    return ImageOps.posterize(img.convert("RGB"), bits)


# Tux Paint's Halftone, from magic/src/halftone.c (halftone_line_callback, line 292).
# A CMYK dot screen: each cell of the grid is painted from the average colour under it,
# so the picture keeps its tone and its colour instead of collapsing to a black screen
# on white. The four channel angles and colours are Tux Paint's own tables.
_CHAN_COLORS = ((0, 255, 255),    # cyan
                (255, 0, 255),    # magenta
                (255, 255, 0),    # yellow
                (0, 0, 0))        # black
_CHAN_ANGLES = (75, 15, 90, 45)
_OFFSET_RADIUS = 2


def _rgb2cmyk(r: float, g: float, b: float) -> tuple[float, float, float, float]:
    if r == 0 and g == 0 and b == 0:
        return 0.0, 0.0, 0.0, 1.0
    c = 1.0 - r / 255.0
    m = 1.0 - g / 255.0
    y = 1.0 - b / 255.0
    least = min(c, m, y)
    return ((c - least) / (1.0 - least), (m - least) / (1.0 - least),
            (y - least) / (1.0 - least), least)


def _in_circle(x: int, y: int, radius: int) -> bool:
    """Tux Paint's in_circle_rad() (tuxpaint.c:21264)."""
    if abs(x) > radius or abs(y) > radius:
        return False
    return (x * x) + (y * y) - (radius * radius) < 0


_HALFTONE_CACHE: dict = {}


def _halftone_geometry(grid: int):
    """Per-channel dot positions for one grid size, worked out once.

    Tux Paint tests coverage at (xxx, yyy) and paints at ((half + ox) % grid, ...),
    so each channel's dot is the same disc, offset by its screen angle.
    """
    if grid in _HALFTONE_CACHE:
        return _HALFTONE_CACHE[grid]
    half = grid // 2
    span = half + 1
    xxx, yyy = np.meshgrid(np.arange(-span, span), np.arange(-span, span))
    channels = []
    for channel in range(4):
        angle = math.radians(_CHAN_ANGLES[channel])
        ox = int(round(math.cos(angle) * _OFFSET_RADIUS))
        oy = int(round(math.sin(angle) * _OFFSET_RADIUS))
        sqx = (half + xxx + ox) % grid
        sqy = (half + yyy + oy) % grid
        masks = {}
        for radius in range(0, grid * 2 + 1):
            inside = ((np.abs(xxx) <= radius) & (np.abs(yyy) <= radius)
                      & ((xxx * xxx + yyy * yyy) - radius * radius < 0))
            masks[radius] = (sqy[inside], sqx[inside])
        dot = tuple((c * 2) & 0xFF for c in _CHAN_COLORS[channel])
        channels.append((masks, np.array(dot, dtype=np.uint8)))
    _HALFTONE_CACHE[grid] = (half, channels)
    return _HALFTONE_CACHE[grid]


def halftone(img: Image.Image, spec: dict, background) -> Image.Image:
    """Tux Paint's Halftone, ported. `size` is the screen's cell size (Tux Paint's is 16)."""
    p = _params(spec, {"size": 16})
    grid = max(4, int(p["size"]))
    half, channels = _halftone_geometry(grid)
    source = np.asarray(img.convert("RGB"), dtype=np.uint8)
    out = source.copy()
    h, w = source.shape[:2]

    for cy in range(half, h + half, grid):
        for cx in range(half, w + half, grid):
            # Average the cell from the picture as it was before the effect.
            x0, x1 = max(0, cx - half), min(w, cx + half)
            y0, y1 = max(0, cy - half), min(h, cy + half)
            if x0 >= x1 or y0 >= y1:
                continue
            cell = source[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)
            cmyk = _rgb2cmyk(float(cell[0]), float(cell[1]), float(cell[2]))

            square = np.full((grid, grid, 3), 255, dtype=np.uint8)
            for channel, (masks, dot) in enumerate(channels):
                radius = int(cmyk[channel] * grid)
                if radius <= 0:
                    continue
                ys, xs = masks[radius]
                square[ys, xs] = np.minimum(square[ys, xs], dot)

            tx0, ty0 = cx - half, cy - half
            vx0, vy0 = max(0, tx0), max(0, ty0)
            vx1, vy1 = min(w, tx0 + grid), min(h, ty0 + grid)
            if vx0 >= vx1 or vy0 >= vy1:
                continue
            out[vy0:vy1, vx0:vx1] = square[vy0 - ty0:vy1 - ty0, vx0 - tx0:vx1 - tx0]
    return Image.fromarray(out, "RGB")


def mirror(img: Image.Image, spec: dict, background) -> Image.Image:
    _params(spec, {})
    return img.transpose(Image.FLIP_LEFT_RIGHT)


def flip(img: Image.Image, spec: dict, background) -> Image.Image:
    _params(spec, {})
    return img.transpose(Image.FLIP_TOP_BOTTOM)


def invert(img: Image.Image, spec: dict, background) -> Image.Image:
    _params(spec, {})
    return ImageOps.invert(img.convert("RGB"))


def shift(img: Image.Image, spec: dict, background) -> Image.Image:
    p = _params(spec, {"dx": 0, "dy": 0})
    out = Image.new("RGB", img.size, tuple(background or (255, 255, 255)))
    out.paste(img.convert("RGB"), (int(p["dx"]), int(p["dy"])))
    return out


def kaleidoscope(img: Image.Image, spec: dict, background) -> Image.Image:
    """Mirror the top-left quadrant into the other three."""
    _params(spec, {})
    w, h = img.size
    q = img.convert("RGB").crop((0, 0, w // 2, h // 2))
    out = Image.new("RGB", (w, h))
    out.paste(q, (0, 0))
    out.paste(q.transpose(Image.FLIP_LEFT_RIGHT), (w // 2, 0))
    out.paste(q.transpose(Image.FLIP_TOP_BOTTOM), (0, h // 2))
    out.paste(q.transpose(Image.ROTATE_180), (w // 2, h // 2))
    return out


def waves(img: Image.Image, spec: dict, background) -> Image.Image:
    """Horizontal sine displacement (Tux Paint's Waves)."""
    p = _params(spec, {"amplitude": 10, "wavelength": 40})
    amp = float(p["amplitude"])
    wavelength = max(2.0, float(p["wavelength"]))
    arr = np.asarray(img.convert("RGB"))
    h, w = arr.shape[:2]
    xs = np.arange(w)
    shift = (amp * np.sin(2 * math.pi * xs / wavelength)).round().astype(int)
    rows = np.arange(h)[:, None]
    cols = np.clip(xs[None, :] + shift[None, :], 0, w - 1)
    return Image.fromarray(arr[rows, cols], "RGB")


EFFECTS = {
    "blur": (blur, {"radius": "pixels of gaussian blur, default 2"}),
    "sharpen": (sharpen, {"amount": "unsharp percent, default 150", "radius": "default 2"}),
    "emboss": (emboss, {}),
    "blocks": (blocks, {"size": "block size in pixels, default 8"}),
    "noise": (noise, {"amount": "0 to 1, default 0.15", "seed": "integer, optional"}),
    "tint": (tint, {"color": "hex or palette name", "strength": "0 to 1, default 0.5"}),
    "silhouette": (silhouette, {"color": "hex or palette name", "tolerance": "0-255, default 24"}),
    "lighten": (lighten, {"amount": "brightness factor, default 1.3"}),
    "darken": (darken, {"amount": "brightness factor, default 0.7"}),
    "posterize": (posterize, {"bits": "1 to 8, default 3"}),
    "halftone": (halftone, {"size": "cell size in pixels, default 16 (Tux Paint's)"}),
    "mirror": (mirror, {}),
    "flip": (flip, {}),
    "invert": (invert, {}),
    "shift": (shift, {"dx": "pixels right", "dy": "pixels down"}),
    "kaleidoscope": (kaleidoscope, {}),
    "waves": (waves, {"amplitude": "pixels, default 10", "wavelength": "pixels, default 40"}),
}

# Options whose value is a colour rather than a number.
COLOR_PARAMS = {"color"}

# halftone is a port of Tux Paint's own magic tool. The rest are PIL implementations of
# the operation each tool names, in the same spirit but not the same pixels.
PORTED = {"halftone"}


def apply_effect(canvas: Image.Image, name: str, spec: dict,
                 region: tuple[int, int, int, int] | None = None,
                 background=None) -> Image.Image:
    if name not in EFFECTS:
        raise AssetError(
            f"no effect named {name!r}. Available: {', '.join(sorted(EFFECTS))}"
        )
    fn = EFFECTS[name][0]
    base = canvas.convert("RGB")
    if region is None:
        return fn(base, {"name": name, **spec}, background)
    x, y, w, h = region
    x = max(0, min(x, base.width - 1))
    y = max(0, min(y, base.height - 1))
    w = max(1, min(w, base.width - x))
    h = max(1, min(h, base.height - y))
    crop = base.crop((x, y, x + w, y + h))
    done = fn(crop, {"name": name, **spec}, background)
    out = base.copy()
    out.paste(done, (x, y))
    return out


def validate_effect(name: str, options: dict) -> None:
    """Raise AssetError if the effect does not exist or does not take these options."""
    if name not in EFFECTS:
        raise AssetError(f"no effect named {name!r}. Available: {', '.join(sorted(EFFECTS))}")
    defaults = {k: None for k in EFFECTS[name][1]}
    _params({"name": name, **options}, defaults)


def describe_effects() -> list[dict]:
    return [{"name": n, "options": opts,
             "source": "port of Tux Paint's magic tool" if n in PORTED
                       else "approximation (same operation, not the same pixels)"}
            for n, (_, opts) in sorted(EFFECTS.items())]
