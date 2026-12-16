"""Tests for tuxscene. Run with `python tests/test_tuxscene.py` or `pytest tests`.

Asset tests need a real Tux Paint data directory; set TUXSCENE_DATA_DIR or pass
--data-dir. Without one they are skipped, because the point is to read the real
formats, not a fixture that happens to agree with the parser.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tuxscene import assets  # noqa: E402
from tuxscene.render import render as render_scene  # noqa: E402
from tuxscene.render import validate_names  # noqa: E402
from tuxscene.scene import SceneError, parse  # noqa: E402

DATA = os.environ.get("TUXSCENE_DATA_DIR") or ""
HAVE_DATA = bool(DATA) and Path(DATA).is_dir()


def _need_data():
    if not HAVE_DATA:
        print("  (skipped: no TUXSCENE_DATA_DIR)")
        return False
    return True


# ------------------------------------------------------------------- parsing


def test_defaults():
    scene = parse("background #ff0000\n")
    assert scene.size == (608, 472), scene.size
    assert scene.background["color"] == (255, 0, 0)


def test_hex_colour_is_not_a_comment():
    text = "# a comment line\nbackground #f6b352\npalette ink=#1b1b1f\n"
    scene = parse(text)
    assert scene.background["color"] == (246, 179, 82), scene.background
    assert scene.palette["ink"] == (27, 27, 31)


def test_palette_defined_after_use():
    scene = parse('stroke points="1,1 2,2" color=ink\npalette ink=#00ff00\n')
    assert scene.commands[0]["color"] == (0, 255, 0)


def test_quoted_value_keeps_spaces():
    scene = parse('text text="hello  world" x=1 y=2\n')
    assert scene.commands[0]["text"] == "hello  world"


def _fails(text, needle, line=None):
    try:
        parse(text, source="t.txt")
    except SceneError as exc:
        assert needle in exc.message, f"{needle!r} not in {exc.message!r}"
        if line is not None:
            assert exc.line == line, f"line {exc.line} != {line}"
        assert "t.txt" in exc.render()
        return
    raise AssertionError(f"expected a SceneError containing {needle!r}")


def test_errors_carry_line_numbers():
    _fails("size 100x100\nstrok points=\"1,1\"\n", "unknown command", 2)
    _fails("size 100x100\nstroke points=\"1,1\" colour=#fff\n", "does not take 'colour'", 2)
    _fails("size 100x100\nstamp x=10 y=10\n", "stamp needs name=", 2)
    _fails("size 100x100\nstroke points=\"1,1\" color=purple\n", "unknown colour", 2)
    _fails("size 100x100\nstroke points=\"1,1 2\"\n", "bad point", 2)
    _fails("size 100x100\nstroke points=\"1,1\" width=wide\n", "must be a number", 2)
    _fails('size 100x100\ntext text="oops\n', "unterminated", 2)
    _fails("size 9999x9999\n", "16 to 4096", 1)
    _fails("size 100x100\nsize 200x200\n", "size given twice", 2)


def test_unknown_names_are_reported_by_check():
    if not _need_data():
        return
    scene = parse('size 100x100\nstroke brush=nosuchbrush points="1,1 2,2"\n'
                  "effect name=sparkle\n")
    problems = validate_names(scene, data=DATA)
    assert len(problems) == 2, problems
    assert problems[0].startswith("2: "), problems[0]
    assert "nosuchbrush" in problems[0]
    assert "sparkle" in problems[1]


# ------------------------------------------------------------------ rendering


def _render(text, **kw):
    scene = parse(text, source="t.txt")
    return render_scene(scene, data=DATA or None, home=kw.get("home"))[0]


def test_shapes_and_background_pixels():
    im = _render('size 100x80\nbackground #102030\n'
                 'shape kind=rect box="0,0 50,80" color=#ff0000 filled=on\n')
    assert im.size == (100, 80)
    assert im.getpixel((10, 10)) == (255, 0, 0)
    assert im.getpixel((70, 10)) == (16, 32, 48)


def test_stroke_uses_the_named_colour():
    # The default brush is soft, so its centre is the drawing colour built up over
    # several impressions rather than one flat pixel of it.
    im = _render('size 200x100\nbackground #ffffff\n'
                 'stroke color=#00ff00 width=20 points="20,50 180,50"\n')
    r, g, b = im.getpixel((100, 50))
    assert g > 230 and r < 40 and b < 40, (r, g, b)


def test_a_stroke_builds_up_density_where_impressions_overlap():
    """A semi-transparent brush must accumulate: one pass is lighter than three."""
    if not _need_data():
        return
    one = _render('size 200x120\nbackground #ffffff\n'
                  'stroke brush=aa_round_seethru_10 color=#000000 width=40 '
                  'points="20,60 180,60"\n')
    three = _render('size 200x120\nbackground #ffffff\n'
                    'stroke brush=aa_round_seethru_10 color=#000000 width=40 '
                    'points="20,60 180,60"\n'
                    'stroke brush=aa_round_seethru_10 color=#000000 width=40 '
                    'points="20,60 180,60"\n'
                    'stroke brush=aa_round_seethru_10 color=#000000 width=40 '
                    'points="20,60 180,60"\n')
    assert three.getpixel((100, 60))[0] < one.getpixel((100, 60))[0] - 40, (
        one.getpixel((100, 60)), three.getpixel((100, 60)))


def test_a_shape_outline_is_drawn_with_the_brush_not_a_vector_line():
    """An unfilled shape's edge must be brush impressions, so a textured brush shows."""
    if not _need_data():
        return
    plain = _render('size 240x160\nbackground #ffffff\n'
                    'shape kind=rect box="40,30 200,130" color=#000000 filled=off\n')
    textured = _render('size 240x160\nbackground #ffffff\n'
                       'shape kind=rect box="40,30 200,130" color=#000000 filled=off '
                       'brush=spray width=26\n')
    inside = plain.getpixel((120, 80))
    assert inside == (255, 255, 255), inside
    edge = [plain.getpixel((x, 30)) for x in range(40, 200)]
    assert any(px[0] < 100 for px in edge), "the outline drew nothing"
    # A spray brush scatters, so its edge is broken up rather than a clean run.
    textured_edge = [textured.getpixel((x, 30))[0] for x in range(60, 180)]
    assert len(set(textured_edge)) > 20, len(set(textured_edge))


def test_a_filled_shape_is_filled_from_the_rim_inwards():
    """do_shape's radius fill: the interior is painted, and it reaches the outline."""
    im = _render('size 240x160\nbackground #ffffff\n'
                 'shape kind=ellipse box="40,20 200,140" color=#cc2222 filled=on\n')
    assert im.getpixel((120, 80)) == (204, 34, 34)
    assert im.getpixel((120, 24)) == (204, 34, 34), "the fill did not reach the top rim"
    assert im.getpixel((20, 80)) == (255, 255, 255), "the fill escaped the shape"


def test_the_solid_fill_shortcut_matches_the_ring_loop():
    """The one-pass fill is only used for an opaque brush, and must match the rings."""
    import numpy as np
    from tuxscene import engine

    text = ('size 200x160\nbackground #ffffff\n'
            'shape kind=ellipse box="40,30 160,130" color=#cc2222 filled=on\n')
    fast = _render(text)
    original = engine.Pen.solid
    engine.Pen.solid = property(lambda self: False)
    try:
        rings = _render(text)
    finally:
        engine.Pen.solid = original
    diff = np.abs(np.asarray(fast).astype(int) - np.asarray(rings).astype(int))
    # The ring loop's integer rounding leaves the odd pixel on the rim a shade different.
    differing = int((diff.max(axis=2) > 8).sum())
    assert differing < 60, differing
    assert diff.mean() < 0.1, diff.mean()


def test_halftone_is_the_cmyk_screen_not_a_black_dot_screen():
    """Tux Paint's Halftone paints the CMYK channel dots, so colour survives."""
    im = _render('size 160x160\nbackground #8c8c8c\n'
                 'effect name=halftone size=16\n')
    colours = {im.getpixel((x, y)) for x in range(0, 160, 3) for y in range(0, 160, 3)}
    assert any(c[0] > 240 and c[1] > 240 and c[2] > 240 for c in colours), "no paper"
    assert any(c == (0, 0, 0) for c in colours), "a neutral grey should print black dots"
    warm = _render('size 160x160\nbackground #d9a06a\n'
                   'effect name=halftone size=16\n')
    warm_colours = {warm.getpixel((x, y)) for x in range(0, 160, 3) for y in range(0, 160, 3)}
    assert any(c[2] < 80 and c[0] > 200 for c in warm_colours), \
        "a warm colour should print yellow/magenta dots, not black ones"


def test_greyscale_brush_is_tinted_not_drawn_black():
    if not _need_data():
        return
    im = _render('size 200x100\nbackground #ffffff\n'
                 'stroke brush=aa_round_24 color=#0000ff width=24 points="20,50 180,50"\n')
    assert im.getpixel((100, 50)) == (0, 0, 255), im.getpixel((100, 50))


def test_rotate_brush_follows_the_stroke():
    if not _need_data():
        return
    right = _render('size 300x300\nbackground #ffffff\n'
                    'stroke brush=arrow color=#000000 width=40 points="100,150 200,150"\n')
    down = _render('size 300x300\nbackground #ffffff\n'
                   'stroke brush=arrow color=#000000 width=40 points="150,100 150,200"\n')

    def bbox(im):
        mask = Image.eval(im.convert("L"), lambda v: 255 if v < 200 else 0)
        return mask.getbbox()

    rw = bbox(right)
    dw = bbox(down)
    assert (rw[2] - rw[0]) > (rw[3] - rw[1]), f"rightward arrow is not wide: {rw}"
    assert (dw[3] - dw[1]) > (dw[2] - dw[0]), f"downward arrow is not tall: {dw}"


def test_text_draws_pixels():
    if not _need_data():
        return
    im = _render('size 300x120\nbackground #ffffff\n'
                 'text text="hi" x=10 y=10 size=48 font=FreeSans color=#000000\n')
    dark = sum(im.convert("L").histogram()[:100])
    assert dark > 50, dark


def test_effect_region_leaves_the_rest_alone():
    im = _render('size 120x60\nbackground #ffffff\n'
                 'shape kind=rect box="0,0 120,60" color=#3366cc filled=on\n'
                 'effect name=blocks size=10 region="0,0,60,60"\n')
    assert im.getpixel((10, 10)) == (51, 102, 204)  # flat block inside the region
    assert im.getpixel((110, 50)) == (51, 102, 204)  # untouched outside it


def test_stamp_scales_with_canvas_and_scale():
    if not _need_data():
        return
    home = Path(tempfile.mkdtemp())
    star = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    ImageDraw.Draw(star).ellipse([0, 0, 99, 99], fill=(255, 0, 0, 255))
    star.save(home / "star.png")
    one = _render(f'size 608x400\nbackground #ffffff\nstamp image={home}/star.png x=304 y=200\n',
                  home=str(home))
    two = _render(f'size 1216x400\nbackground #ffffff\nstamp image={home}/star.png x=608 y=200\n',
                  home=str(home))
    assert one.getpixel((304, 200)) == (255, 0, 0)
    assert two.getpixel((608, 200)) == (255, 0, 0)
    # a stamp is sized for a 608-wide canvas, so it doubles when the canvas does
    assert two.getpixel((608 + 70, 200)) == (255, 0, 0)
    assert one.getpixel((304 + 70, 200)) == (255, 255, 255)


# --------------------------------------------------------------------- assets


def _tmp_home():
    return Path(tempfile.mkdtemp())


def _leaf_png(path: Path, size=(48, 24)):
    im = Image.new("LA", size, (0, 0))
    ImageDraw.Draw(im).ellipse([0, 0, size[0] - 1, size[1] - 1], fill=(255, 255))
    im.save(path)
    return path


def test_add_brush_writes_the_documented_layout():
    if not _need_data():
        return
    home = _tmp_home()
    src = _leaf_png(home / "leaf.png")
    result = assets.add_brush(str(src), "leaf", data=Path(DATA), home=home,
                              description="A leaf", sizes=[12, 24], spacing=6)
    brushes = home / "brushes"
    assert (brushes / "leaf.png").is_file()
    assert (brushes / "leaf_12.png").is_file() and (brushes / "leaf_24.png").is_file()
    assert (brushes / "leaf.txt").read_text().strip() == "A leaf"
    assert (brushes / "leaf.dat").read_text().strip() == "spacing=6"
    assert Image.open(brushes / "leaf_12.png").size == (24, 12)
    assert len(result["created"]) == 5
    listed = {b["name"]: b for b in assets.list_brushes(Path(DATA), home)}
    assert listed["leaf"]["description"] == "A leaf"
    assert listed["leaf"]["spacing"] == 6
    assert listed["leaf"]["from"] == "personal"


def test_add_stamp_writes_image_description_and_options():
    if not _need_data():
        return
    home = _tmp_home()
    src = home / "star.png"
    im = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
    ImageDraw.Draw(im).polygon([(30, 0), (60, 45), (0, 45)], fill=(255, 200, 0, 255))
    im.save(src)
    assets.add_stamp(str(src), "star", "A gold star.", data=Path(DATA), home=home,
                     category="mine/shapes", scale=1.5, colorable=True)
    d = home / "stamps" / "mine" / "shapes"
    assert (d / "star.png").is_file()
    assert (d / "star.txt").read_text().splitlines()[0] == "A gold star."
    dat = (d / "star.dat").read_text()
    assert "colorable" in dat and "scale 1.5" in dat
    rows = assets.list_stamps(Path(DATA), home, category="mine")
    assert rows and rows[0]["name"] == "star" and rows[0]["description"] == "A gold star."
    assert rows[0]["colorable"] is True and rows[0]["scale"] == 1.5


def test_add_starter_writes_title_and_options():
    if not _need_data():
        return
    home = _tmp_home()
    src = home / "frame.png"
    Image.new("RGBA", (608, 472), (0, 0, 0, 0)).save(src)
    assets.add_starter(str(src), "frame", data=Path(DATA), home=home,
                       title="A picture frame", allowscale="both", background="#ffffff")
    d = home / "starters"
    assert (d / "frame.png").is_file()
    assert (d / "frame.txt").read_text().strip() == "A picture frame"
    assert "allowscale=both" in (d / "frame.dat").read_text()


def test_opaque_brush_gets_the_solid_rectangle_warning():
    if not _need_data():
        return
    home = _tmp_home()
    src = home / "solid.png"
    Image.new("RGB", (20, 20), (255, 255, 255)).save(src)
    result = assets.add_brush(str(src), "solid", data=Path(DATA), home=home)
    assert any("no alpha channel" in w for w in result["warnings"]), result["warnings"]


def test_duplicate_asset_needs_overwrite():
    if not _need_data():
        return
    home = _tmp_home()
    src = _leaf_png(home / "leaf.png")
    assets.add_brush(str(src), "leaf", data=Path(DATA), home=home)
    try:
        assets.add_brush(str(src), "leaf", data=Path(DATA), home=home)
    except assets.AssetError as exc:
        assert "already exists" in str(exc)
    else:
        raise AssertionError("a second add should have been refused")
    assets.add_brush(str(src), "leaf", data=Path(DATA), home=home, overwrite=True)


def test_animated_brush_cycles_frames():
    if not _need_data():
        return
    home = _tmp_home()
    sheet = Image.new("LA", (72, 24), (0, 0))
    for i in range(3):
        ImageDraw.Draw(sheet).ellipse([i * 24 + 2, 2, i * 24 + 21, 21], fill=(255, 255))
    sheet.save(home / "spin.png")
    assets.add_brush(str(home / "spin.png"), "spin", data=Path(DATA), home=home,
                     frames=3, spacing=8)
    listed = {b["name"]: b for b in assets.list_brushes(Path(DATA), home)}
    assert listed["spin"]["frames"] == 3
    im = _render('size 200x100\nbackground #ffffff\n'
                 'stroke brush=spin color=#000000 width=24 points="20,50 180,50"\n',
                 home=str(home))
    assert im.getpixel((100, 50))[0] < 100


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("test_")]


def main() -> int:
    failed = 0
    for fn in TESTS:
        try:
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {fn.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {fn.__name__}")
    print(f"\n{len(TESTS) - failed}/{len(TESTS)} passed"
          + ("" if HAVE_DATA else "  (asset tests skipped: set TUXSCENE_DATA_DIR)"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
