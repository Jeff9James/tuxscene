"""The scene format: a strict line-based grammar, with errors that name the line.

A scene is plain text. One directive per line, `#` starts a comment, blank lines are
ignored. Every directive is a command word followed by `key=value` pairs; values with
spaces are double quoted. Colours are `#rgb`, `#rrggbb`, `rgb(r,g,b)` or a palette name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DEFAULT_SIZE = (608, 472)  # Tux Paint's reference canvas, the size its stamps are drawn for
MAX_SIDE = 4096
MIN_SIDE = 16

COMMANDS = {
    "size": {"required": [], "optional": ["width", "height"]},
    "background": {"required": [], "optional": ["color", "template"]},
    "palette": {"required": [], "optional": "*"},
    "stroke": {"required": ["points"], "optional": ["brush", "color", "width", "opacity",
                                                    "spacing", "seed"]},
    "stamp": {"required": ["x", "y"], "optional": ["name", "image", "scale", "color",
                                                    "mirror", "flip"]},
    "text": {"required": ["text"], "optional": ["x", "y", "size", "font", "color",
                                                "bold", "italic"]},
    "fill": {"required": ["color"], "optional": ["x", "y"]},
    "shape": {"required": ["kind", "box"], "optional": ["color", "filled", "width",
                                                         "brush", "opacity", "spacing"]},
    "effect": {"required": ["name"], "optional": ["region", "*"]},
}

TRUE_WORDS = {"on", "true", "yes", "1"}
FALSE_WORDS = {"off", "false", "no", "0"}


class SceneError(Exception):
    """A malformed scene. Carries the line number so the writer can fix it."""

    def __init__(self, message: str, line: int | None = None, source: str = "scene"):
        self.message = message
        self.line = line
        self.source = source
        super().__init__(self.render())

    def render(self) -> str:
        if self.line is None:
            return f"{self.source}: {self.message}"
        return f"{self.source}:{self.line}: {self.message}"


@dataclass
class Scene:
    size: tuple[int, int] = DEFAULT_SIZE
    background: dict = field(default_factory=lambda: {"color": (255, 255, 255)})
    palette: dict = field(default_factory=dict)
    commands: list = field(default_factory=list)

    def color(self, value, line: int, source: str) -> tuple[int, int, int]:
        return parse_color(value, self.palette, line, source)


# ------------------------------------------------------------------- tokenizer


def tokenize(text: str) -> list[str]:
    """Split on whitespace, keeping double-quoted runs together, honouring \\" and \\\\."""
    tokens, buf, quoted, i = [], [], False, 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text) and text[i + 1] in ('"', "\\"):
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == '"':
            quoted = not quoted
            i += 1
            continue
        if ch.isspace() and not quoted:
            if buf:
                tokens.append("".join(buf))
                buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if quoted:
        raise SceneError("unterminated double quote")
    if buf:
        tokens.append("".join(buf))
    return tokens


# ------------------------------------------------------------------ value types


def parse_color(value, palette: dict, line: int | None, source: str) -> tuple[int, int, int]:
    if isinstance(value, tuple):
        return value
    text = str(value).strip()
    if text.lower() in palette:
        return palette[text.lower()]
    if text.startswith("#"):
        hexpart = text[1:]
        if len(hexpart) == 3:
            hexpart = "".join(c * 2 for c in hexpart)
        if not re.fullmatch(r"[0-9a-fA-F]{6}", hexpart):
            raise SceneError(f"bad colour {text!r}: expected #rgb or #rrggbb", line, source)
        return tuple(int(hexpart[i:i + 2], 16) for i in (0, 2, 4))
    m = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", text)
    if m:
        vals = tuple(int(g) for g in m.groups())
        if any(v > 255 for v in vals):
            raise SceneError(f"bad colour {text!r}: rgb values must be 0-255", line, source)
        return vals
    known = ", ".join(sorted(palette)) or "none defined"
    raise SceneError(
        f"unknown colour {text!r}. Use #rrggbb, rgb(r,g,b) or a palette name (palette: {known})",
        line, source)


def parse_bool(value, key: str, line: int, source: str) -> bool:
    text = str(value).strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    raise SceneError(f"{key} must be on or off, got {value!r}", line, source)


def parse_number(value, key: str, line: int, source: str, *, minimum=None, maximum=None,
                 integer=False) -> float:
    try:
        num = float(str(value).strip())
    except ValueError:
        raise SceneError(f"{key} must be a number, got {value!r}", line, source)
    if integer and num != int(num):
        raise SceneError(f"{key} must be a whole number, got {value!r}", line, source)
    if minimum is not None and num < minimum:
        raise SceneError(f"{key} must be at least {minimum}, got {value!r}", line, source)
    if maximum is not None and num > maximum:
        raise SceneError(f"{key} must be at most {maximum}, got {value!r}", line, source)
    return int(num) if integer else num


def parse_points(value, line: int, source: str) -> list[tuple[float, float]]:
    text = str(value).replace(";", " ").strip()
    pairs = [p for p in text.split() if p]
    points = []
    for pair in pairs:
        parts = pair.split(",")
        if len(parts) != 2:
            raise SceneError(f"bad point {pair!r}: write points as x,y", line, source)
        try:
            points.append((float(parts[0]), float(parts[1])))
        except ValueError:
            raise SceneError(f"bad point {pair!r}: x and y must be numbers", line, source)
    if len(points) < 1:
        raise SceneError("stroke needs at least one point", line, source)
    return points


def parse_box(value, line: int, source: str) -> tuple[float, float, float, float]:
    pts = parse_points(value, line, source)
    if len(pts) != 2:
        raise SceneError("box must be two corners, like \"10,10 200,120\"", line, source)
    (x1, y1), (x2, y2) = pts
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def parse_region(value, line: int, source: str) -> tuple[int, int, int, int]:
    text = str(value).replace(";", " ").strip()
    if " " in text:
        nums = [parse_number(v, "region", line, source, integer=True) for v in text.split()]
    else:
        nums = [parse_number(v, "region", line, source, integer=True) for v in text.split(",")]
    if len(nums) != 4:
        raise SceneError('region must be four numbers: x,y,width,height', line, source)
    return tuple(nums)  # type: ignore[return-value]


# ---------------------------------------------------------------------- parser


def parse(text: str, source: str = "scene") -> Scene:
    scene = Scene()
    seen_size = seen_background = False
    size_line = None

    # Palette first, so colours can be named in any order in the rest of the scene.
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = _strip_comment(raw).strip()
        if not line:
            continue
        try:
            tokens = tokenize(line)
        except SceneError as exc:
            raise SceneError(exc.message, lineno, source)
        if tokens and tokens[0].lower() == "palette":
            args = {}
            for tok in tokens[1:]:
                if "=" not in tok:
                    raise SceneError("palette wants name=#rrggbb pairs", lineno, source)
                key, _, val = tok.partition("=")
                args[key.strip().lower()] = val
            scene.palette.update(_build("palette", args, scene, lineno, source))

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = _strip_comment(raw).strip()
        if not line:
            continue
        try:
            tokens = tokenize(line)
        except SceneError as exc:
            raise SceneError(exc.message, lineno, source)

        cmd = tokens[0].lower()
        if cmd not in COMMANDS:
            raise SceneError(
                f"unknown command {tokens[0]!r}. Commands are: {', '.join(COMMANDS)}", lineno, source)
        spec = COMMANDS[cmd]
        args: dict = {}

        for tok in tokens[1:]:
            if "=" in tok:
                key, _, val = tok.partition("=")
                key = key.strip().lower()
                if "*" not in spec["optional"] and key not in spec["required"] + spec["optional"]:
                    allowed = ", ".join(spec["required"] + spec["optional"])
                    raise SceneError(
                        f"{cmd} does not take {key!r} (accepts: {allowed})", lineno, source)
                args[key] = val
            elif cmd == "size" and not args:
                args["_positional"] = tok
            elif cmd in ("background", "palette") and not args:
                args["_positional"] = tok
            else:
                raise SceneError(
                    f"expected key=value, got {tok!r}. Quote values that contain spaces", lineno, source)

        missing = [k for k in spec["required"] if k not in args]
        if missing:
            raise SceneError(f"{cmd} needs {', '.join(missing)}", lineno, source)

        entry = _build(cmd, args, scene, lineno, source)
        if cmd == "size":
            if seen_size:
                raise SceneError("size given twice", lineno, source)
            seen_size = True
            size_line = lineno
            scene.size = entry
            continue
        if cmd == "background":
            if seen_background:
                raise SceneError("background given twice", lineno, source)
            seen_background = True
            scene.background = entry
            continue
        if cmd == "palette":
            continue  # already applied in the pre-pass
        entry["line"] = lineno
        scene.commands.append(entry)

    w, h = scene.size
    for side, name in ((w, "width"), (h, "height")):
        if not MIN_SIDE <= side <= MAX_SIDE:
            raise SceneError(f"canvas {name} must be {MIN_SIDE} to {MAX_SIDE} pixels, got {side}",
                             size_line, source)
    return scene


HEX_TOKEN = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?(?=$|[\s\"'\]])")


def _strip_comment(raw: str) -> str:
    """Drop a trailing comment. `#` starts a comment at line start or after a space,
    unless it is a hex colour like #f6b352."""
    in_quotes = False
    for i, ch in enumerate(raw):
        if ch == '"' and (i == 0 or raw[i - 1] != "\\"):
            in_quotes = not in_quotes
            continue
        if ch != "#" or in_quotes:
            continue
        if i == 0 or raw[i - 1].isspace():
            if HEX_TOKEN.match(raw, i):
                continue
            return raw[:i]
    return raw


def _build(cmd: str, args: dict, scene: Scene, line: int, source: str):
    if cmd == "size":
        if "_positional" in args:
            text = args["_positional"].lower()
            m = re.fullmatch(r"(\d+)\s*[x×]\s*(\d+)", text)
            if not m:
                raise SceneError(f"size wants WIDTHxHEIGHT, like 800x600, got {args['_positional']!r}",
                                 line, source)
            return (int(m.group(1)), int(m.group(2)))
        if "width" not in args or "height" not in args:
            raise SceneError("size wants WIDTHxHEIGHT or width= and height=", line, source)
        return (parse_number(args["width"], "width", line, source, integer=True),
                parse_number(args["height"], "height", line, source, integer=True))

    if cmd == "background":
        if "template" in args:
            return {"template": args["template"]}
        value = args.get("color", args.get("_positional"))
        if value is None:
            return {"color": (255, 255, 255)}
        return {"color": scene.color(value, line, source)}

    if cmd == "palette":
        if "_positional" in args:
            raise SceneError("palette wants name=#rrggbb pairs", line, source)
        if not args:
            raise SceneError("palette needs at least one name=#rrggbb pair", line, source)
        return {k.lower(): scene.color(v, line, source) for k, v in args.items()}

    if cmd == "stroke":
        entry = {
            "cmd": "stroke",
            "points": parse_points(args["points"], line, source),
            "brush": args.get("brush"),
            "color": scene.color(args.get("color", "#000000"), line, source),
            # Omitted means the brush draws at its own size, which is what Tux Paint does.
            "width": (parse_number(args["width"], "width", line, source, minimum=1,
                                   maximum=MAX_SIDE) if "width" in args else None),
            "opacity": parse_number(args.get("opacity", 1.0), "opacity", line, source, minimum=0, maximum=1),
            "spacing": (parse_number(args["spacing"], "spacing", line, source, minimum=1)
                        if "spacing" in args else None),
            "seed": (parse_number(args["seed"], "seed", line, source, integer=True)
                     if "seed" in args else 0),
        }
        if entry["brush"] is None:
            entry["brush"] = None
        return entry

    if cmd == "stamp":
        if "name" not in args and "image" not in args:
            raise SceneError("stamp needs name= (an installed stamp) or image= (a PNG path)",
                             line, source)
        return {
            "cmd": "stamp",
            "name": args.get("name"),
            "image": args.get("image"),
            "x": parse_number(args["x"], "x", line, source),
            "y": parse_number(args["y"], "y", line, source),
            "scale": parse_number(args.get("scale", 1.0), "scale", line, source, minimum=0.01, maximum=20),
            "color": (scene.color(args["color"], line, source) if "color" in args else None),
            "mirror": parse_bool(args["mirror"], "mirror", line, source) if "mirror" in args else False,
            "flip": parse_bool(args["flip"], "flip", line, source) if "flip" in args else False,
        }

    if cmd == "text":
        return {
            "cmd": "text",
            "text": args["text"],
            "x": parse_number(args.get("x", 0), "x", line, source),
            "y": parse_number(args.get("y", 0), "y", line, source),
            "size": parse_number(args.get("size", 48), "size", line, source, minimum=4, maximum=600),
            "font": args.get("font"),
            "color": scene.color(args.get("color", "#000000"), line, source),
            "bold": parse_bool(args["bold"], "bold", line, source) if "bold" in args else False,
            "italic": parse_bool(args["italic"], "italic", line, source) if "italic" in args else False,
        }

    if cmd == "fill":
        return {
            "cmd": "fill",
            "color": scene.color(args["color"], line, source),
            "x": parse_number(args.get("x", 0), "x", line, source, integer=True),
            "y": parse_number(args.get("y", 0), "y", line, source, integer=True),
        }

    if cmd == "shape":
        kind = str(args["kind"]).lower()
        if kind not in ("rect", "ellipse", "polygon"):
            raise SceneError(f"shape kind must be rect, ellipse or polygon, got {kind!r}", line, source)
        entry = {
            "cmd": "shape",
            "kind": kind,
            "box": parse_box(args["box"], line, source),
            "color": scene.color(args.get("color", "#000000"), line, source),
            "filled": parse_bool(args["filled"], "filled", line, source) if "filled" in args else True,
            # Tux Paint's Shape tool draws with one fixed small brush and has no width,
            # brush or opacity control; these are tuxscene's own, and leaving them out
            # gives exactly what the application would draw.
            "width": (parse_number(args["width"], "width", line, source, minimum=1)
                      if "width" in args else None),
            "brush": args.get("brush"),
            "opacity": parse_number(args.get("opacity", 1.0), "opacity", line, source,
                                    minimum=0, maximum=1),
            "spacing": (parse_number(args["spacing"], "spacing", line, source, minimum=1)
                        if "spacing" in args else None),
        }
        if kind == "polygon":
            pts = parse_points(args["box"], line, source)
            if len(pts) < 3:
                raise SceneError("polygon needs at least three points in box=", line, source)
            entry["points"] = pts
        return entry

    if cmd == "effect":
        rest = {k: v for k, v in args.items() if k not in ("name", "region")}
        return {
            "cmd": "effect",
            "name": args["name"].lower(),
            "options": rest,
            "region": parse_region(args["region"], line, source) if "region" in args else None,
        }

    raise SceneError(f"unhandled command {cmd!r}", line, source)
