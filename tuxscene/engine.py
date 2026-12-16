"""Tux Paint's drawing model, ported from its own C.

Every routine here is a port of a named function in Tux Paint 0.9.35, so a scene
drawn by tuxscene puts down the same marks the application would:

    Pen.__init__ / _render_frame  <- render_brush()   src/tuxpaint.c:12394
    Pen.blit                      <- blit_brush()     src/tuxpaint.c:7357
    Pen.brush_draw                <- brush_draw()     src/tuxpaint.c:7207
    Pen.stroke                    <- paint/line tools src/tuxpaint.c:5425
    do_shape                      <- do_shape()       src/tuxpaint.c:15827

Tux Paint is Copyright (C) 2002-2024 Bill Kendrick and others, released under the
GNU GPL v2 or later. Because this file is a port rather than an independent
implementation, tuxscene as a whole is distributed under the GPL v2 or later.
See LICENSE.

What the port is for: Tux Paint has no vector primitive. A shape is an outline
walked with the brush plus a fill made of concentric brush rings, and a stroke is
a line walked one pixel at a time with a spacing counter, each impression
alpha-blended onto the canvas. Drawing that way is what makes the output carry
the brush's own texture and build up density where impressions overlap.
"""

from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw

from .brushes import Brush

# BRUSH_DIRECTION_* (src/tuxpaint.c:1963) mapped to the (column, row) cell of the
# 3x3 compass grid that blit_brush() reads for a directional brush.
_DIRECTION_CELL = {
    0: (2, 1),  # right
    1: (2, 2),  # down-right
    2: (1, 2),  # down
    3: (0, 2),  # down-left
    4: (0, 1),  # left
    5: (0, 0),  # up-left
    6: (1, 0),  # up
    7: (2, 0),  # up-right
    8: (1, 1),  # none
}
DIRECTION_NONE = 8


class Canvas:
    """The drawing surface: RGBA pixels, with impressions alpha-composited onto it.

    Tux Paint blits every brush impression with SDL_BLENDMODE_BLEND, so overlapping
    impressions accumulate: that is what gives a soft or semi-transparent brush its
    build-up. Nothing here ever pastes an impression opaquely.
    """

    def __init__(self, width: int, height: int, background=(255, 255, 255)):
        self.width = int(width)
        self.height = int(height)
        self.px = np.empty((self.height, self.width, 4), dtype=np.uint8)
        self.px[..., :3] = np.array(background, dtype=np.uint8)
        self.px[..., 3] = 255

    # -- pixels ------------------------------------------------------------

    def composite(self, impression: Image.Image, x: int, y: int) -> None:
        """Alpha-composite `impression` with its top-left corner at (x, y), clipped."""
        src = np.asarray(impression, dtype=np.uint8)
        sh, sw = src.shape[:2]
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.width, x + sw), min(self.height, y + sh)
        if x0 >= x1 or y0 >= y1:
            return
        sub = src[y0 - y:y1 - y, x0 - x:x1 - x]
        dst = self.px[y0:y1, x0:x1]
        a = sub[..., 3:4].astype(np.uint16)
        if not a.any():
            return
        dst[..., :3] = ((sub[..., :3].astype(np.uint16) * a
                         + dst[..., :3].astype(np.uint16) * (255 - a)) // 255).astype(np.uint8)

    def paint_mask(self, mask: Image.Image, color, opacity: float = 1.0) -> None:
        """Paint one flat colour through an 8-bit coverage mask (used by the fill fast path)."""
        m = np.asarray(mask, dtype=np.uint16)
        if opacity < 1.0:
            m = (m * float(opacity)).astype(np.uint16)
        a = m[..., None]
        dst = self.px[..., :3]
        dst[:] = ((np.array(color, dtype=np.uint16) * a
                   + dst.astype(np.uint16) * (255 - a)) // 255).astype(np.uint8)

    def to_image(self) -> Image.Image:
        return Image.fromarray(self.px, "RGBA")

    def replace(self, image: Image.Image) -> None:
        """Take a new pixel buffer (effects work on PIL images)."""
        self.px = np.asarray(image.convert("RGBA"), dtype=np.uint8).copy()
        self.height, self.width = self.px.shape[:2]


class Pen:
    """A brush loaded with one colour: Tux Paint's `img_cur_brush` plus its counters."""

    def __init__(self, brush: Brush, color, *, width: float | None = None,
                 opacity: float = 1.0, spacing: float | None = None, seed: int = 0):
        self.brush = brush
        self.color = tuple(int(c) for c in color)
        self.opacity = float(opacity)
        native_h = max(1, brush.cell_size[1])
        # Tux Paint draws a brush at its own size; `width` is tuxscene's scale control.
        self.scale = 1.0 if width is None else max(1.0, float(width)) / native_h
        # Default spacing is the brush height / 4 (loadbrush_callback, tuxpaint.c:8500),
        # in canvas pixels; a .dat `spacing=` overrides it.
        base = brush.spacing if brush.spacing is not None else native_h // 4
        self.spacing = int(round(base * self.scale)) if spacing is None else int(round(spacing))
        self.rng = random.Random(seed or 1234)
        self.counter = 0
        self.frame = 0
        self.placed = 0
        self.frames = [self._render_frame(i) for i in range(max(1, brush.frames))]
        self.cell_size = self.frames[0].size if not brush.directional else (
            self.frames[0].width // 3, self.frames[0].height // 3)

    # -- render_brush() ----------------------------------------------------

    def _render_frame(self, index: int) -> Image.Image:
        """render_brush(): greyscale pixels take the drawing colour, colour pixels
        are averaged with it, and the PNG's alpha is kept as the mark."""
        frame = self.brush.frame(index).convert("RGBA")
        if self.scale != 1.0:
            frame = frame.resize((max(1, round(frame.width * self.scale)),
                                  max(1, round(frame.height * self.scale))), Image.LANCZOS)
        arr = np.asarray(frame, dtype=np.uint8).copy()
        rgb = arr[..., :3].astype(np.int16)
        grey = (rgb[..., 0] == rgb[..., 1]) & (rgb[..., 1] == rgb[..., 2])
        col = np.array(self.color, dtype=np.int16)
        out = np.empty_like(rgb)
        out[grey] = col
        if (~grey).any():
            out[~grey] = (rgb[~grey] + col) >> 1
        arr[..., :3] = out.astype(np.uint8)
        if self.opacity < 1.0:
            arr[..., 3] = (arr[..., 3] * self.opacity).astype(np.uint8)
        return Image.fromarray(arr, "RGBA")

    @property
    def solid(self) -> bool:
        """True when every impression is a fully opaque fixed shape, so overlap adds
        nothing. The shape fill uses this to paint its rings in one pass."""
        if self.brush.rotate or self.brush.directional or self.brush.chaotic:
            return False
        if len(self.frames) != 1:
            return False
        return bool((np.asarray(self.frames[0])[..., 3] == 255).all())

    # -- blit_brush() ------------------------------------------------------

    def blit(self, canvas: Canvas, x: int, y: int, direction: int, rotation: float | None) -> None:
        """Draw one impression. (x, y) is the top-left corner of the brush, which is
        what brush_draw() passes after subtracting half the brush, exactly as the C
        sets its destination rect."""
        self.counter += 1
        if self.counter < self.spacing:
            return
        self.counter = 0

        if len(self.frames) > 1:
            if self.brush.random_frames:
                previous = self.frame
                while self.frame == previous:
                    self.frame = self.rng.randrange(len(self.frames))
            else:
                self.frame = (self.frame + 1) % len(self.frames)

        img = self.frames[self.frame]
        if self.brush.directional:
            col, row = _DIRECTION_CELL.get(direction, (1, 1))
            cw, ch = img.width // 3, img.height // 3
            img = img.crop((col * cw, row * ch, (col + 1) * cw, (row + 1) * ch))
        w, h = img.size
        if (self.brush.rotate or self.brush.chaotic) and rotation is not None:
            # rotozoomSurface(brush, rotation, 1.0, SMOOTHING_ON): positive angles turn
            # the art anticlockwise, which is what PIL's rotate() does too.
            img = img.rotate(rotation, resample=Image.BICUBIC, expand=True)
            x += (w >> 1) - (img.width >> 1)
            y += (h >> 1) - (img.height >> 1)

        canvas.composite(img, x, y)
        self.placed += 1

    # -- brush_draw() ------------------------------------------------------

    def brush_draw(self, canvas: Canvas, x1: float, y1: float, x2: float, y2: float) -> None:
        """Walk a line one pixel at a time, dropping a brush impression every
        `spacing` pixels. Tux Paint walks by column and fills the vertical run
        between the line at x and the line at x+dx, which is why a stroke has no
        gaps between its impressions."""
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        w, h = self.cell_size

        rotation: float | None = None
        direction = DIRECTION_NONE
        if self.brush.directional or self.brush.rotate:
            angle = int(math.degrees(math.atan2(y2 - y1, x2 - x1)))
            if self.brush.directional:
                angle += 22
                if angle < 0:
                    angle += 360
                if x1 != x2 or y1 != y2:
                    direction = angle // 45
            else:
                rotation = 270 - angle if (x1 != x2 or y1 != y2) else 360
        if self.brush.chaotic:
            rotation = self.rng.randrange(36) * 10

        x1 -= w >> 1
        y1 -= h >> 1
        x2 -= w >> 1
        y2 -= h >> 1

        if x2 != x1:
            slope = (y2 - y1) / (x2 - x1)
            intercept = y1 - slope * x1
            step = 1 if x2 >= x1 else -1
            x = x1
            while x != x2:
                top = int(slope * x + intercept)
                bottom = int(slope * (x + step) + intercept)
                if top > bottom:
                    for y in range(top, bottom - 1, -1):
                        self.blit(canvas, x, y, direction, rotation)
                else:
                    for y in range(top, bottom + 1):
                        self.blit(canvas, x, y, direction, rotation)
                x += step
        else:
            low, high = (y2, y1) if y1 > y2 else (y1, y2)
            for y in range(low, high + 1):
                self.blit(canvas, x1, y, direction, rotation)

    # -- the paint tool ----------------------------------------------------

    def stroke(self, canvas: Canvas, points) -> int:
        """A freehand stroke: consecutive brush_draw() calls, exactly as the paint and
        line tools make them. The spacing counter carries across the whole stroke."""
        # reset_brush_counter(): a rotating brush waits for movement before its first
        # impression; every other brush draws at once.
        self.counter = 0 if self.brush.rotate else 999
        pts = [(float(x), float(y)) for x, y in points]
        if not pts:
            return 0
        if len(pts) == 1:
            self.brush_draw(canvas, pts[0][0], pts[0][1], pts[0][0], pts[0][1])
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            self.brush_draw(canvas, ax, ay, bx, by)
        return self.placed


# ---------------------------------------------------------------- do_shape()


def _ring_points(rx: int, ry: int, sides: int, init_ang: float, valley: int,
                 xx: int, yy: int, cx: float = 0.0, cy: float = 0.0) -> list[tuple[float, float]]:
    """One ring of the shape as a closed polyline: the vertices at radius (xx, yy),
    with the valley points between them for a star."""
    angle_skip = 360.0 / sides
    out: list[tuple[float, float]] = []
    for side in range(sides):
        a1 = math.radians(angle_skip * side + init_ang)
        a2 = math.radians(angle_skip * (side + 1) + init_ang)
        out.append((math.cos(a1) * xx + cx, -math.sin(a1) * yy + cy))
        if valley != 100:
            mid = (a1 + a2) / 2.0
            out.append((math.cos(mid) * xx * valley / 100.0 + cx,
                        -math.sin(mid) * yy * valley / 100.0 + cy))
    return out


def _walk_closed(pen: Pen, canvas: Canvas, ring: list[tuple[float, float]]) -> None:
    closed = ring + [ring[0]]
    for (ax, ay), (bx, by) in zip(closed, closed[1:]):
        pen.brush_draw(canvas, ax, ay, bx, by)


def do_shape(pen: Pen, canvas: Canvas, sx: float, sy: float, nx: float, ny: float, *,
             sides: int, init_ang: float, valley: int = 100, filled: bool = True) -> dict:
    """Port of do_shape() (tuxpaint.c:15827) in corner mode with no rotation.

    The outline is walked with the brush, and a filled shape is then filled by
    drawing the same outline again and again at every radius from the outside in,
    which is how Tux Paint fills a shape (the C calls it a "lame radius-based fill").
    """
    sx, sy, nx, ny = int(sx), int(sy), int(nx), int(ny)
    rx = abs(nx - sx) // 2
    ry = abs(ny - sy) // 2

    if rx < 15 and ry < 15:
        rx = ry = 15
    rx = max(rx, 2)
    ry = max(ry, 2)

    # Corner mode: scale up so the shape's vertices reach the corners of the box.
    angle_skip = 360.0 / sides
    max_x = max_y = 0.0
    for side in range(sides):
        a1 = math.radians(angle_skip * side + init_ang)
        max_x = max(max_x, abs(math.cos(a1) * rx))
        max_y = max(max_y, abs(-math.sin(a1) * ry))
    if max_x < rx:
        rx = (rx * rx) // int(max_x)
    if max_y < ry:
        ry = (ry * ry) // int(max_y)

    cx = sx + int((nx - sx) / 2)
    cy = sy + int((ny - sy) / 2)

    # render_brush() resets the spacing counter, so a shape starts counting at zero.
    pen.counter = 0
    impressions = pen.placed

    outline = _ring_points(rx, ry, sides, init_ang, valley, rx, ry, cx, cy)
    _walk_closed(pen, canvas, outline)

    if filled and rx > 0 and ry > 0:
        if pen.solid:
            # Same pixels as the ring loop for a brush whose impressions are opaque and
            # identical: the shape's interior, grown by the brush, painted in one pass.
            # Tux Paint's own shape brush, aa_round_03, is exactly that.
            mask = Image.new("L", (canvas.width, canvas.height), 0)
            draw = ImageDraw.Draw(mask)
            draw.polygon(outline, fill=255)
            k = max(pen.cell_size)
            if k > 1:
                draw.line(outline + [outline[0]], fill=255, width=k, joint="curve")
            canvas.paint_mask(mask, pen.color, pen.opacity)
            pen.placed += 1
        else:
            # The radius fill itself: every ring from the outside in, in brush.
            for xx in range(max(abs(rx), abs(ry)), 0, -1):
                yy = min(xx * rx // ry, xx * ry // rx)
                _walk_closed(pen, canvas, _ring_points(rx, ry, sides, init_ang, valley,
                                                       xx, yy, cx, cy))

    return {"radius": [rx, ry], "centre": [cx, cy], "sides": sides,
            "impressions": pen.placed - impressions}


def do_polygon(pen: Pen, canvas: Canvas, points, filled: bool = True) -> dict:
    """A free polygon, which Tux Paint's shape tool does not have.

    Drawn in Tux Paint's model rather than as a vector: the outline is walked with
    the brush, and the fill is the same shape shrunk toward its centre one pixel at
    a time, which is the ring fill above for a shape with no radius of its own.
    """
    pts = [(float(x), float(y)) for x, y in points]
    pen.counter = 0
    impressions = pen.placed
    closed = pts + [pts[0]]
    for (ax, ay), (bx, by) in zip(closed, closed[1:]):
        pen.brush_draw(canvas, ax, ay, bx, by)
    if filled:
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        reach = max(math.hypot(p[0] - cx, p[1] - cy) for p in pts)
        for k in range(int(reach), 0, -1):
            scale = k / reach
            ring = [(cx + (p[0] - cx) * scale, cy + (p[1] - cy) * scale) for p in pts]
            ring = ring + [ring[0]]
            for (ax, ay), (bx, by) in zip(ring, ring[1:]):
                pen.brush_draw(canvas, ax, ay, bx, by)
    return {"sides": len(pts), "impressions": pen.placed - impressions}
