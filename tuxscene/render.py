"""Turn a parsed scene into a PNG."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import brushes as brush_mod
from .assets import AssetError, list_fonts, list_stamps, data_dir, home_dir
from .effects import COLOR_PARAMS, apply_effect, validate_effect
from .scene import Scene, SceneError

STAMP_REFERENCE_WIDTH = 608  # Tux Paint sizes stamps for a 608x472 canvas


def _resolve_stamp(name: str, data: Path, home: Path) -> dict:
    rows = list_stamps(data, home)
    match = [r for r in rows if r["name"] == name]
    if not match:
        if "/" in name:
            cat, _, leaf = name.rpartition("/")
            match = [r for r in rows if r["name"] == leaf and r["category"] == cat.strip("/")]
    if not match:
        names = [r["name"] for r in rows][:15]
        raise AssetError(f"no stamp named {name!r}. Installed include: {', '.join(names)}"
                         + (" ..." if len(names) == 15 else ""))
    if len(match) > 1:
        options = ", ".join(f"{m['category']}/{m['name']}" for m in match)
        raise AssetError(f"stamp name {name!r} is ambiguous; use one of: {options}")
    return match[0]


def _resolve_font(name: str | None, bold: bool, italic: bool, data: Path, home: Path):
    fonts = list_fonts(data, home)
    if not fonts:
        return ImageFont.load_default(), "PIL default"
    by_name = {f["name"].lower(): f["path"] for f in fonts}
    base = (name or "FreeSans").lower()
    if base not in by_name:
        raise AssetError(
            f"no font named {name!r}. Installed: {', '.join(sorted(by_name)[:15])}"
        )
    suffix_sets = {
        (False, False): [""],
        (True, False): ["Bold", "-Bold", "_Bold"],
        (False, True): ["Oblique", "Italic", "-Italic", "_Italic"],
        (True, True): ["BoldOblique", "BoldItalic", "Bold-Oblique", "Bold_Italic"],
    }
    for suffix in suffix_sets[(bold, italic)]:
        candidate = by_name.get((base + suffix).lower())
        if candidate:
            return candidate, Path(candidate).stem
    return by_name[base], Path(by_name[base]).stem


def _load_stamp_image(entry: dict | None, image_path: str | None) -> Image.Image:
    path = image_path if image_path else entry["path"]
    p = Path(path).expanduser()
    if p.suffix.lower() == ".svg":
        raise AssetError(f"{p} is an SVG stamp; this renderer only draws PNG stamps "
                         "(SVG needs librsvg, which is not part of PIL)")
    if not p.is_file():
        raise AssetError(f"stamp image not found: {p}")
    im = Image.open(p).convert("RGBA")
    im.load()
    return im


def render(scene: Scene, *, data: str | None = None, home: str | None = None) -> tuple[Image.Image, dict]:
    """Draw the scene. Returns the image and a per-command summary."""
    try:
        data_path = data_dir(data)
        data_problem = None
    except AssetError as exc:
        # A scene of shapes, solid strokes and effects needs no Tux Paint data at all;
        # only assets do, and those report the real reason below.
        data_path = Path("/nonexistent-tuxpaint-data")
        data_problem = str(exc)
    home_path = home_dir(home)
    width, height = scene.size

    def need_data(what: str) -> None:
        if data_problem:
            raise AssetError(f"{what} needs Tux Paint's data directory: {data_problem}")

    if "template" in scene.background:
        tpl = Path(scene.background["template"]).expanduser()
        if not tpl.is_file():
            raise AssetError(f"background template not found: {tpl}")
        src = Image.open(tpl).convert("RGB")
        scale = max(width / src.width, height / src.height)
        src = src.resize((max(1, round(src.width * scale)), max(1, round(src.height * scale))),
                         Image.LANCZOS)
        left = (src.width - width) // 2
        top = (src.height - height) // 2
        canvas = src.crop((left, top, left + width, top + height))
        background_rgb = (255, 255, 255)
    else:
        background_rgb = tuple(scene.background["color"])
        canvas = Image.new("RGB", (width, height), background_rgb)

    canvas = canvas.convert("RGBA")
    summary = {"size": [width, height], "background": list(background_rgb), "ops": [],
               "stamps": [], "brushes": [], "fonts": [], "effects": []}

    for entry in scene.commands:
        cmd = entry["cmd"]
        line = entry["line"]
        try:
            if cmd == "stroke":
                if entry["brush"]:
                    need_data(f"brush {entry['brush']!r}")
                    brush = brush_mod.load_brush(entry["brush"], data_path, home_path)
                    summary["brushes"].append(brush.name)
                else:
                    brush = brush_mod.solid_round(int(entry["width"]))
                placed = brush_mod.stroke(
                    canvas, brush, entry["points"], entry["color"], int(entry["width"]),
                    opacity=entry["opacity"], spacing=entry["spacing"], seed=entry["seed"])
                summary["ops"].append({"cmd": "stroke", "line": line, "points": len(entry["points"]),
                                       "impressions": placed, "brush": brush.name})

            elif cmd == "stamp":
                if entry["name"]:
                    need_data(f"stamp {entry['name']!r}")
                entry_row = (_resolve_stamp(entry["name"], data_path, home_path)
                             if entry["name"] else None)
                im = _load_stamp_image(entry_row, entry["image"])
                dat_scale = float(entry_row["scale"]) if entry_row else 1.0
                canvas_scale = width / STAMP_REFERENCE_WIDTH
                factor = canvas_scale * dat_scale * entry["scale"]
                if factor != 1.0:
                    im = im.resize((max(1, round(im.width * factor)),
                                    max(1, round(im.height * factor))), Image.LANCZOS)
                if entry["mirror"]:
                    im = im.transpose(Image.FLIP_LEFT_RIGHT)
                if entry["flip"]:
                    im = im.transpose(Image.FLIP_TOP_BOTTOM)
                if entry["color"] is not None:
                    if entry_row and entry_row["colorable"]:
                        solid = Image.new("RGBA", im.size, (*entry["color"], 255))
                        solid.putalpha(im.getchannel("A"))
                        im = solid
                    else:
                        im = brush_mod.tint_shape(im, entry["color"])
                canvas.paste(im, (round(entry["x"] - im.width / 2), round(entry["y"] - im.height / 2)), im)
                summary["ops"].append({"cmd": "stamp", "line": line,
                                       "name": entry["name"] or entry["image"],
                                       "placed_size": [im.width, im.height]})
                if entry_row:
                    summary["stamps"].append(entry_row["name"])

            elif cmd == "text":
                need_data("text")
                font_path, font_label = _resolve_font(entry["font"], entry["bold"],
                                                      entry["italic"], data_path, home_path)
                font = ImageFont.truetype(font_path, int(entry["size"]))
                draw = ImageDraw.Draw(canvas)
                text = entry["text"].replace("\\n", "\n")
                draw.multiline_text((entry["x"], entry["y"]), text, font=font,
                                    fill=(*entry["color"], 255), spacing=4)
                summary["ops"].append({"cmd": "text", "line": line, "chars": len(text),
                                       "font": font_label, "size": entry["size"]})
                summary["fonts"].append(font_label)

            elif cmd == "fill":
                ImageDraw.floodfill(canvas, (int(entry["x"]), int(entry["y"])),
                                    (*entry["color"], 255), thresh=24)
                summary["ops"].append({"cmd": "fill", "line": line, "color": list(entry["color"])})

            elif cmd == "shape":
                draw = ImageDraw.Draw(canvas)
                color = (*entry["color"], 255)
                if entry["kind"] == "rect":
                    draw.rectangle(entry["box"], fill=color if entry["filled"] else None,
                                   outline=None if entry["filled"] else color,
                                   width=int(entry["width"]))
                elif entry["kind"] == "ellipse":
                    draw.ellipse(entry["box"], fill=color if entry["filled"] else None,
                                 outline=None if entry["filled"] else color,
                                 width=int(entry["width"]))
                else:
                    pts = [tuple(p) for p in entry["points"]]
                    if entry["filled"]:
                        draw.polygon(pts, fill=color)
                    else:
                        draw.line(pts + [pts[0]], fill=color, width=int(entry["width"]),
                                  joint="curve")
                summary["ops"].append({"cmd": "shape", "line": line, "kind": entry["kind"]})

            elif cmd == "effect":
                options = {}
                for key, value in entry["options"].items():
                    if key in COLOR_PARAMS:
                        options[key] = scene.color(value, line, "scene")
                    else:
                        try:
                            options[key] = float(value)
                        except ValueError:
                            raise SceneError(f"effect option {key} must be a number, got {value!r}",
                                             line, "scene")
                canvas = apply_effect(canvas, entry["name"], options, entry["region"],
                                      background_rgb)
                summary["ops"].append({"cmd": "effect", "line": line, "name": entry["name"]})
                summary["effects"].append(entry["name"])

            else:  # pragma: no cover - parser rejects anything else
                raise SceneError(f"cannot render {cmd!r}", line, "scene")

        except AssetError as exc:
            raise SceneError(str(exc), line, "scene")
        except SceneError:
            raise
        except Exception as exc:
            raise SceneError(f"{cmd} failed: {exc}", line, "scene")

    return canvas.convert("RGB"), summary


def render_file(path: str | Path, out: str | Path | None = None, *,
                data: str | None = None, home: str | None = None) -> tuple[Path, dict]:
    from .scene import parse

    src = Path(path).expanduser()
    if not src.is_file():
        raise SceneError(f"scene file not found: {src}")
    scene = parse(src.read_text(encoding="utf-8"), source=str(src))
    image, summary = render(scene, data=data, home=home)
    target = Path(out).expanduser() if out else src.with_suffix(".png")
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
    summary["output"] = str(target)
    summary["bytes"] = target.stat().st_size
    return target, summary


def validate_names(scene: Scene, *, data: str | None = None,
                   home: str | None = None) -> list[str]:
    """Resolve every asset a scene names, without drawing. Returns problem strings."""
    from .effects import EFFECTS

    data_path = data_dir(data)
    home_path = home_dir(home)
    problems: list[str] = []
    for entry in scene.commands:
        line = entry["line"]
        try:
            if entry["cmd"] == "stroke" and entry.get("brush"):
                brush_mod.load_brush(entry["brush"], data_path, home_path)
            elif entry["cmd"] == "stamp" and entry.get("name"):
                _resolve_stamp(entry["name"], data_path, home_path)
            elif entry["cmd"] == "stamp" and entry.get("image"):
                _load_stamp_image(None, entry["image"])
            elif entry["cmd"] == "text":
                _resolve_font(entry.get("font"), entry["bold"], entry["italic"],
                              data_path, home_path)
            elif entry["cmd"] == "effect":
                validate_effect(entry["name"], entry["options"])
        except AssetError as exc:
            problems.append(f"{line}: {exc}")
    return problems


render_scene = render  # alias exported by the package; keeps `tuxscene.render` a module
