# tuxscene

Write Tux Paint pictures and Tux Paint assets from plain text.

You write a small scene file. `tuxscene` draws it to a PNG that Tux Paint can open, and
writes brushes, stamps and starters into the directory layout Tux Paint reads. Tux Paint
itself never launches, so this works over SSH, in a container, and on a machine where Tux
Paint is not installed at all.

The drawing model is a port of Tux Paint's own, not an approximation of it. A stroke is a
line walked one pixel at a time with a spacing counter, each brush impression
alpha-composited onto the canvas, and a shape is an outline walked with the brush plus a
fill made of concentric brush rings. That is what makes the output carry the brush's
texture and build up density where impressions overlap.

## The limit this works around

Tux Paint is an SDL window. It has no scripting API, no command line for drawing, and no
headless mode. The only stable interface it exposes is its own data model:

* `brushes/`, `stamps/`, `fonts/`, `starters/`, `templates/` hold PNG images plus small
  text files, all documented in [Extending Tux Paint](https://tuxpaint.org/docs/en/html/EXTENDING.html).
* finished pictures are PNG.
* the personal copy of those directories lives in `~/.tuxpaint/`, which is where new
  content goes so Tux Paint picks it up without touching the system install.

So the interface is files: text in, PNG out. No daemon, no transport, nothing to keep
running. A model writes a scene, runs one command, and opens the PNG.

## What is ported, and from where

`tuxscene/engine.py` ports Tux Paint 0.9.35's drawing model function by function:

| here | Tux Paint |
| --- | --- |
| `Pen._render_frame` | `render_brush()` — `src/tuxpaint.c:12394`. Greyscale brush pixels take the drawing colour, colour brush pixels are averaged with it, the PNG's alpha is kept as the mark. |
| `Pen.blit` | `blit_brush()` — `src/tuxpaint.c:7357`. The spacing counter, the frame advance (cycle or random), the 3x3 compass grid for `directional`, rotation for `rotate` and `chaotic`. |
| `Pen.brush_draw` | `brush_draw()` — `src/tuxpaint.c:7207`. The line walk: by column, filling the vertical run between the line at x and the line at x+dx. |
| `Pen.stroke` | the paint and line tools — `src/tuxpaint.c:5425`. Consecutive `brush_draw` calls with one counter carried across the whole stroke. |
| `do_shape` | `do_shape()` — `src/tuxpaint.c:15827`. Outline walked with the brush, then the radius fill: the same outline drawn again at every radius from the outside in. Geometry from `shapes.h`. |
| `effects.halftone` | `halftone_line_callback()` — `magic/src/halftone.c:292`. The CMYK dot screen, with Tux Paint's own channel angles and colours. |

Because these are ports rather than independent implementations, **tuxscene is licensed
under the GNU GPL v2 or later**, as Tux Paint is. It was MIT before this port; a derived
work of GPL code cannot stay MIT. See `LICENSE`. Tux Paint is Copyright (C) 2002-2024 Bill
Kendrick and others. No Tux Paint code is shipped here; what is ported is the algorithm.

Two deliberate differences from the application:

* **The default brush.** Tux Paint opens on `aa_round_03`, the first file in `brushes/`,
  which is a 3x3 hard dot. tuxscene's default is `aa_round_fuzz`, a soft brush, so a scene
  that names no brush reads as paint. Name `brush=aa_round_03` for exactly what Tux Paint
  starts with.
* **Brush size.** Tux Paint draws every brush at its own size. tuxscene adds `width=` to
  scale it, and omitting `width` gives Tux Paint's behaviour.

## Install

```sh
pip install -e .
```

Needs Python 3.9+, Pillow and numpy. Nothing paid, nothing network-bound.

`tuxscene` looks for Tux Paint's data directory in `/usr/share/tuxpaint`,
`/usr/local/share/tuxpaint`, `/usr/share/tuxpaint/data` and `/opt/tuxpaint/share/tuxpaint`,
then `$TUXSCENE_DATA_DIR`, then `$TUXPAINT_DATA_DIR`. Point it somewhere else with
`--data-dir`. The personal directory is `~/.tuxpaint` unless you pass `--home` or set
`$TUXSCENE_HOME`.

With no data directory at all, a scene of shapes, strokes and effects still renders: the
default brush falls back to a built-in soft round, and the Shape tool's brush to a built-in
3x3 square, which is what `aa_round_03` is.

## Commands

| command | what it does |
| --- | --- |
| `tuxscene render scene.txt -o out.png` | draw the scene, write a PNG |
| `tuxscene render scene.txt --to-tuxpaint` | also copy the PNG into `~/.tuxpaint/saved` so it shows in Tux Paint's Open dialog |
| `tuxscene check scene.txt` | validate the scene, including that every brush, stamp and font it names exists |
| `tuxscene where` | the directories in use and what is installed |
| `tuxscene brushes` / `stamps` / `fonts` / `starters` / `templates` | list what Tux Paint can see |
| `tuxscene effects` | the effects the renderer can do, with their options, and whether each is a port or an approximation |
| `tuxscene brush add leaf.png --name leaf --desc "A leaf" --size 12 --size 24` | write a brush |
| `tuxscene stamp add star.png --name star --desc "A gold star." --category mine` | write a stamp |
| `tuxscene starter add frame.png --name frame --title "A picture frame"` | write a starter |

Every listing command and every `add` takes `--json`.

## The scene format

Plain text, one directive per line. `#` starts a comment (a hex colour like `#f6b352` is
not a comment). Values containing spaces go in double quotes. Blank lines are ignored.

```
# Sunset over water: thick passes, a shape, a stamp, text, and one effect.
size 800x500
palette glow=#f6b352 rose=#e2793d sea=#26445e ink=#2a2622 sun=#f7d98a

background #fdf6e3
stroke brush=impasto color=glow width=80 opacity=0.8 points="20,60 200,50 420,68 620,52 790,66"
shape kind=ellipse box="470,110 660,300" color=sun filled=on
stroke brush=water_still color=sea width=90 points="10,390 780,372"
stamp name=vehicles/ship/sail_boat1 x=200 y=392 scale=0.11
text text="tuxscene" x=40 y=40 size=64 font=FreeSansBold color=ink
effect name=blur radius=1
```

Order matters: each directive draws over what came before, so a background goes first and an
effect that should not touch a stroke goes before it.

### Directives

| directive | required | optional |
| --- | --- | --- |
| `size WxH` | canvas size, 16 to 4096 per side. Default `608x472`, the canvas Tux Paint sizes its stamps for | `width=` and `height=` instead of `WxH` |
| `background` | a colour, or `template=path.png` | |
| `palette` | one or more `name=#rrggbb` pairs | may appear anywhere; colours resolve in any order |
| `stroke` | `points="x,y x,y ..."` | `brush=` (default `aa_round_fuzz`), `color=` (default `#000000`), `width=` (default: the brush's own size), `opacity=` 0 to 1, `spacing=` in pixels, `seed=` for chaotic and random brushes |
| `stamp` | `x=`, `y=`, and `name=` (an installed stamp) or `image=` (a PNG path) | `scale=`, `color=`, `mirror=on`, `flip=on` |
| `text` | `text="..."` | `x=`, `y=`, `size=` in pixels, `font=`, `color=`, `bold=on`, `italic=on`. `\n` starts a new line |
| `fill` | `color=` | `x=`, `y=` (default `0,0`) |
| `shape` | `kind=rect\|ellipse\|polygon`, `box="x1,y1 x2,y2"` (polygon: three or more points) | `color=`, `filled=on\|off`, `brush=`, `width=`, `opacity=`, `spacing=` |
| `effect` | `name=` | the effect's own options, plus `region="x,y,width,height"` to limit it to a rectangle |

Colours are `#rgb`, `#rrggbb`, `rgb(r,g,b)` or a palette name. Booleans are
`on/off`, `true/false`, `yes/no`, `1/0`.

A `stamp` is sized the way Tux Paint sizes it: the PNG is scaled by
`canvas width / 608`, then by any `scale` in the stamp's own `.dat`, then by your `scale=`.

### Shapes

`rect` and `ellipse` are Tux Paint's Shape tool geometry, drawn the way `do_shape()` draws
it: the outline is walked with the brush, and a filled shape is then filled by drawing that
same outline again at every radius from the outside in.

Tux Paint's Shape tool always uses one fixed brush, `aa_round_03`, so its shapes come out
flat with hard, aliased edges. That is what you get by default here too, because that is
what Tux Paint draws. The `brush=` option on a shape is tuxscene's own: it uses the named
brush for the outline and the fill, which is how you get texture inside a shape. It costs
real time on a large shape, because the ring fill then draws thousands of impressions of a
big brush.

`polygon` is tuxscene's own too. Tux Paint's Shape tool has no free polygon; this one is
drawn in the same model, outline walked with the brush and the inside filled by shrinking
the polygon toward its centre one pixel at a time.

### Validation

A bad scene stops at the first problem, with the line number and the reason. Nothing is
drawn from a scene that does not parse:

```
$ tuxscene check bad.txt
error: bad.txt:2: unknown command 'strok'. Commands are: size, background, palette, stroke, stamp, text, fill, shape, effect
$ echo $?
1
```

What the other mistakes look like, and the line they report:

| line in the scene | error |
| --- | --- |
| `stroke points="1,1" colour=#fff` | `stroke does not take 'colour' (accepts: points, brush, color, width, opacity, spacing, seed)` |
| `stroke points="1,1" color=purple` | `unknown colour 'purple'. Use #rrggbb, rgb(r,g,b) or a palette name (palette: none defined)` |
| `stroke points="1,1 2"` | `bad point '2': write points as x,y` |
| `stroke points="1,1" width=wide` | `width must be a number, got 'wide'` |
| `text text="oops` | `unterminated double quote` |
| `size 9999x9999` | `canvas width must be 16 to 4096 pixels, got 9999` |
| `stroke brush=nosuchbrush points="1,1 2,2"` | `no brush named 'nosuchbrush'. Installed: aa_round_03, aa_round_06, aa_round_12, ...` |
| `effect name=sparkle` | `no effect named 'sparkle'. Available: blocks, blur, darken, ...` |
| `effect name=blur radius=2 amount=3` | `effect 'blur' does not take a 'amount' option (accepts: radius)` |

`check` resolves asset names too, so a typo in a brush or stamp is caught before rendering.

### Effects

`blur`, `sharpen`, `emboss`, `blocks`, `noise`, `tint`, `silhouette`, `lighten`, `darken`,
`posterize`, `halftone`, `mirror`, `flip`, `invert`, `shift`, `kaleidoscope`, `waves`.
`tuxscene effects` prints each one with its options, and says which are ports and which are
approximations.

`halftone` is a port of Tux Paint's own Magic tool: a CMYK dot screen, each cell painted
from the average colour under it with Tux Paint's four screen angles. It keeps colour,
which a black dot screen does not, and it reproduces Tux Paint's own crude tone: greys hold
their tone, while a saturated colour pushes toward the process primaries because the dots
overlap. That is the C's behaviour, not a porting shortcut.

Everything else is a PIL implementation of the operation the Tux Paint tool names. They do
what the name says; they are not the same pixels as Tux Paint's plugins, and they are
labelled as approximations for that reason.

## Worked examples

`examples/sunset.txt` renders to `examples/sunset.png`: thick impasto passes for the sky,
the Shape tool's ellipse for the sun, `water_still` streaks for the sea, a boat stamp, text
and a blur. The impasto marks are individual brush impressions, and you can see the bristle
texture and the paper showing between passes.

![sunset](examples/sunset.png)

`examples/robot.txt` uses a rotating brush (`arrow`, which ships with `rotate` in its
`.dat`), a shaped brush with a wider `spacing=`, a stamp, two text lines, and the ported
Halftone over the ground.

![robot](examples/robot.png)

`examples/hills.txt` is the paint picture: broad impasto bands for the sky and each hill,
`fluff` clouds, `spray` grass, and Tux Paint's tree and bird stamps. Nothing in it is a flat
vector shape.

![hills](examples/hills.png)

All three render against a plain Tux Paint install with its stamps package, with nothing to
add first.

## Adding assets

A brush is a PNG whose alpha channel is the shape; greyscale pixels take the drawing
colour, colour pixels are tinted. Tux Paint draws a solid rectangle if the PNG has no
transparency, so `brush add` warns when that is about to happen.

```sh
tuxscene brush add leaf.png --name leaf --desc "A leaf" --size 12 --size 24 --size 48 --spacing 30
```

```
brushes/leaf.png        the brush
brushes/leaf_12.png     size variants, 12 px tall and 24 px tall
brushes/leaf_24.png
brushes/leaf_48.png
brushes/leaf.txt        first line is the description, then `fr.utf8=...` translations
brushes/leaf.dat        spacing=30
```

A brush's `.dat` also takes `frames=N` (animated, frames laid out left to right),
`random`, `directional` (3x3 grid of compass shapes), `rotate` (turn to follow the stroke)
and `chaotic`. The renderer honours all of them; the default spacing is brush height / 4,
as documented.

A stamp is a PNG plus its description; the description is not optional, because it is what
Tux Paint shows the user:

```sh
tuxscene stamp add star.png --name star --desc "A gold star." --category mine/shapes --scale 1.5 --colorable
```

```
stamps/mine/shapes/star.png
stamps/mine/shapes/star.txt    "A gold star."
stamps/mine/shapes/star.dat    colorable
                               scale 1.5
```

A starter is the picture Tux Paint opens onto, with an optional `-back` background image
and the `allowscale`, `background` and `gravity` options:

```sh
tuxscene starter add outline.png --name frame --title "A picture frame" --allowscale both --background '#ffffff'
```

```
starters/frame.png
starters/frame.txt    "A picture frame"
starters/frame.dat    allowscale=both
                      background=#ffffff
```

The same files, in the same order, are what Tux Paint ships: compare
`stamps/naturalforces/lightningbolt.png` with its `.txt` and `.dat` (`colorable`,
`scale 2`, `noflip`) in a Tux Paint data directory.

## What this deliberately leaves out

* **SVG stamps and starters.** Tux Paint loads them; PIL cannot rasterise SVG. A `.svg`
  stamp is reported as unsupported rather than silently skipped.
* **Tintable stamps.** `--tintable` writes the documented `.dat` line so Tux Paint can
  hue-shift the stamp, but the renderer itself only fills (`colorable`) or tints by
  blending. Tux Paint's ±18° primary-hue search is not reimplemented.
* **Sound.** No `.ogg` or `.wav` writing; Tux Paint's sounds are a separate file kind.
* **The starter overlay layer.** The renderer writes starter files Tux Paint can open, but
  its own canvas has no immutable overlay layer above the drawing, and no eraser that
  restores a background image.
* **Tux Paint's save-file sidecar.** Saving from Tux Paint attaches a `.dat` naming the
  starter a picture came from. `--to-tuxpaint` copies a plain PNG; it does not write that.
* **The eraser, the smudge and the rest of the UI.** No tool state, no undo stack, no
  window. A scene is a list of marks, drawn in order.
* **The other Magic tools as ports.** Only Halftone is ported. The rest are approximations,
  and the ones PIL cannot do honestly at all (fisheye, drip, ribbon, real rainbow,
  craquelure, glass tile, tooth, tornado) are not approximated. What is there is listed by
  `tuxscene effects`.
* **The application itself.** No window is driven, no keystrokes are synthesised. If you
  want the Magic tools exactly as Tux Paint draws them, run Tux Paint.

## Tested

```sh
$ TUXSCENE_DATA_DIR=/usr/share/tuxpaint python3 tests/test_tuxscene.py
ok   test_a_filled_shape_is_filled_from_the_rim_inwards
ok   test_a_shape_outline_is_drawn_with_the_brush_not_a_vector_line
ok   test_a_stroke_builds_up_density_where_impressions_overlap
ok   test_add_brush_writes_the_documented_layout
ok   test_add_stamp_writes_image_description_and_options
ok   test_add_starter_writes_title_and_options
ok   test_animated_brush_cycles_frames
ok   test_defaults
ok   test_duplicate_asset_needs_overwrite
ok   test_effect_region_leaves_the_rest_alone
ok   test_errors_carry_line_numbers
ok   test_greyscale_brush_is_tinted_not_drawn_black
ok   test_halftone_is_the_cmyk_screen_not_a_black_dot_screen
ok   test_hex_colour_is_not_a_comment
ok   test_opaque_brush_gets_the_solid_rectangle_warning
ok   test_palette_defined_after_use
ok   test_quoted_value_keeps_spaces
ok   test_rotate_brush_follows_the_stroke
ok   test_shapes_and_background_pixels
ok   test_stamp_scales_with_canvas_and_scale
ok   test_stroke_uses_the_named_colour
ok   test_text_draws_pixels
ok   test_the_solid_fill_shortcut_matches_the_ring_loop
ok   test_unknown_names_are_reported_by_check

24/24 passed
```

Without a Tux Paint data directory the asset tests skip and the rest still pass, because a
scene of shapes, strokes and effects needs no Tux Paint install.

## License

GNU GPL v2 or later. See `LICENSE`.

tuxscene is Copyright (C) 2026 Jeffrin James. The drawing model in `tuxscene/engine.py`
and the Halftone effect are ported from Tux Paint, Copyright (C) 2002-2024 Bill Kendrick
and others, which is why the whole of tuxscene carries the GPL. No Tux Paint code is
included; what is ported is the algorithm, with the function each one comes from named in
the source.
