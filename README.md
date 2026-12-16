# tuxscene

Write Tux Paint pictures and Tux Paint assets from plain text.

You write a small scene file. `tuxscene` draws it to a PNG that Tux Paint can open, and
writes brushes, stamps and starters into the directory layout Tux Paint reads. Tux Paint
itself never launches, so this works over SSH, in a container, and on a machine where Tux
Paint is not installed at all.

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

## Commands

| command | what it does |
| --- | --- |
| `tuxscene render scene.txt -o out.png` | draw the scene, write a PNG |
| `tuxscene render scene.txt --to-tuxpaint` | also copy the PNG into `~/.tuxpaint/saved` so it shows in Tux Paint's Open dialog |
| `tuxscene check scene.txt` | validate the scene, including that every brush, stamp and font it names exists |
| `tuxscene where` | the directories in use and what is installed |
| `tuxscene brushes` / `stamps` / `fonts` / `starters` / `templates` | list what Tux Paint can see |
| `tuxscene effects` | the effects the renderer can do, with their options |
| `tuxscene brush add leaf.png --name leaf --desc "A leaf" --size 12 --size 24` | write a brush |
| `tuxscene stamp add star.png --name star --desc "A gold star." --category mine` | write a stamp |
| `tuxscene starter add frame.png --name frame --title "A picture frame"` | write a starter |

Every listing command and every `add` takes `--json`.

## The scene format

Plain text, one directive per line. `#` starts a comment (a hex colour like `#f6b352` is
not a comment). Values containing spaces go in double quotes. Blank lines are ignored.

```
# Sunset over water: shapes, a brush stroke, a stamp, text, and one effect.
size 800x500
palette sky=#f6b352 sun=#e8552d ink=#1b1b1f water=#27405e

background #fdf6e3
shape kind=rect box="0,300 800,500" color=water filled=on
shape kind=ellipse box="300,120 500,320" color=sun filled=on
stroke brush=aa_round_24 color=ink width=10 points="60,420 200,400 340,430 520,405 760,425"
stamp name=blackcat x=650 y=360 scale=1.4
text text="tuxscene" x=40 y=40 size=64 font=FreeSansBold color=ink
effect name=blur radius=2 region="0,280,800,40"
```

Order matters: each directive draws over what came before, so a background goes first and
an effect that should not touch a stroke goes before it.

### Directives

| directive | required | optional |
| --- | --- | --- |
| `size WxH` | canvas size, 16 to 4096 per side. Default `608x472`, the canvas Tux Paint sizes its stamps for | `width=` and `height=` instead of `WxH` |
| `background` | a colour, or `template=path.png` | |
| `palette` | one or more `name=#rrggbb` pairs | may appear anywhere; colours resolve in any order |
| `stroke` | `points="x,y x,y ..."` | `brush=` (default: solid round), `color=` (default `#000000`), `width=` (default 12), `opacity=` 0 to 1, `spacing=` in pixels, `seed=` for chaotic brushes |
| `stamp` | `x=`, `y=`, and `name=` (an installed stamp) or `image=` (a PNG path) | `scale=`, `color=`, `mirror=on`, `flip=on` |
| `text` | `text="..."` | `x=`, `y=`, `size=` in pixels, `font=`, `color=`, `bold=on`, `italic=on`. `\n` starts a new line |
| `fill` | `color=` | `x=`, `y=` (default `0,0`) |
| `shape` | `kind=rect\|ellipse\|polygon`, `box="x1,y1 x2,y2"` (polygon: three or more points) | `color=`, `filled=on\|off`, `width=` for outlines |
| `effect` | `name=` | the effect's own options, plus `region="x,y,width,height"` to limit it to a rectangle |

Colours are `#rgb`, `#rrggbb`, `rgb(r,g,b)` or a palette name. Booleans are
`on/off`, `true/false`, `yes/no`, `1/0`.

A `stamp` is sized the way Tux Paint sizes it: the PNG is scaled by
`canvas width / 608`, then by any `scale` in the stamp's own `.dat`, then by your `scale=`.
A `stroke` with no `brush=` draws a filled circle, which is what Tux Paint's plainest
round brush does.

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
`tuxscene effects` prints each one with its options and defaults.

These are PIL implementations of the operations Tux Paint's Magic tools name. They do what
the name says, and they are not pixel-identical to Tux Paint's C plugins.

## Worked example

`examples/sunset.txt` renders to `examples/sunset.png`:

![sunset](examples/sunset.png)

`examples/robot.txt` uses a rotating brush (`arrow`, which ships with `rotate` in its
`.dat`), a shaped brush with a wider `spacing=`, a stamp, two effects and a multi-line
text run. Both example scenes render against a plain Tux Paint install, with nothing to
add first:

![robot](examples/robot.png)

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
* **Magic tools that cannot be done honestly with PIL.** Fisheye, drip, ribbon, real
  rainbow, craquelure, glass tile, tooth, tornado, smudge and the rest are not
  approximated. What is there is listed by `tuxscene effects`.
* **The application itself.** No window is driven, no keystrokes are synthesised. If you
  want the Magic tools exactly as Tux Paint draws them, run Tux Paint.

## Tested

```sh
$ TUXSCENE_DATA_DIR=/usr/share/tuxpaint python3 tests/test_tuxscene.py
ok   test_add_brush_writes_the_documented_layout
ok   test_add_stamp_writes_image_description_and_options
ok   test_add_starter_writes_title_and_options
ok   test_animated_brush_cycles_frames
ok   test_defaults
ok   test_duplicate_asset_needs_overwrite
ok   test_effect_region_leaves_the_rest_alone
ok   test_errors_carry_line_numbers
ok   test_greyscale_brush_is_tinted_not_drawn_black
ok   test_hex_colour_is_not_a_comment
ok   test_opaque_brush_gets_the_solid_rectangle_warning
ok   test_palette_defined_after_use
ok   test_quoted_value_keeps_spaces
ok   test_rotate_brush_follows_the_stroke
ok   test_shapes_and_background_pixels
ok   test_stamp_scales_with_canvas_and_scale
ok   test_stroke_uses_the_named_colour
ok   test_text_draws_pixels
ok   test_unknown_names_are_reported_by_check

19/19 passed
```

Without a Tux Paint data directory the asset tests skip and the rest still pass, because a
scene of shapes, solid strokes and effects needs no Tux Paint install.

## License

MIT. Tux Paint itself is GPL; this is a separate program that reads and writes its file
formats, and ships none of its code.
