"""Tux Paint data model: read installed assets, write new ones in the documented layout.

Formats follow https://tuxpaint.org/docs/en/html/EXTENDING.html
  brushes/    <name>.png  (+ <name>.txt description, + <name>.dat options)
  stamps/     <category dirs>/<name>.png|.svg (+ .txt, .dat, .ogg)
  fonts/      <name>.ttf
  starters/   <name>.png|.svg (+ <name>.txt title, + <name>.dat, + <name>-back.png)
  templates/  <name>.png|.jpg|.svg
Personal directory on Linux is ~/.tuxpaint (per the same docs), which is where
new assets go so Tux Paint finds them without touching the system data dir.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from PIL import Image

IMAGE_EXT = {".png", ".svg", ".jpg", ".jpeg", ".kpx"}
STAMP_IMAGE_EXT = {".png", ".svg"}
BRUSH_EXT = {".png"}

DEFAULT_DATA_DIRS = [
    "/usr/share/tuxpaint",
    "/usr/local/share/tuxpaint",
    "/usr/share/tuxpaint/data",
    "/opt/tuxpaint/share/tuxpaint",
]


class AssetError(Exception):
    """A problem with Tux Paint data on disk (missing dir, bad image, bad name)."""


# ---------------------------------------------------------------- directories


def data_dir(explicit: str | None = None) -> Path:
    """System data directory holding the shipped brushes, stamps, fonts, starters."""
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_dir():
            raise AssetError(f"data directory does not exist: {p}")
        return p
    env = os.environ.get("TUXSCENE_DATA_DIR") or os.environ.get("TUXPAINT_DATA_DIR")
    if env:
        p = Path(env).expanduser()
        if not p.is_dir():
            raise AssetError(f"TUXSCENE_DATA_DIR is set but does not exist: {p}")
        return p
    for cand in DEFAULT_DATA_DIRS:
        p = Path(cand)
        if p.is_dir() and any((p / s).is_dir() for s in ("brushes", "stamps", "fonts")):
            return p
    raise AssetError(
        "no Tux Paint data directory found. Pass --data-dir, or set TUXSCENE_DATA_DIR. "
        f"Looked in: {', '.join(DEFAULT_DATA_DIRS)}"
    )


def home_dir(explicit: str | None = None) -> Path:
    """Personal Tux Paint directory: new brushes/stamps/starters go here."""
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("TUXSCENE_HOME") or os.environ.get("TUXPAINT_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".tuxpaint"


def savedir(home: Path) -> Path:
    return home / "saved"


def search_dirs(kind: str, data: Path, home: Path) -> list[Path]:
    """Personal dir first so a user asset with the same name wins, like Tux Paint."""
    dirs = [home / kind]
    if kind != "fonts":
        dirs.append(data / kind)
    else:
        dirs.append(data / "fonts")
    return [d for d in dirs if d.is_dir()]


# ---------------------------------------------------------------- text formats


def parse_dat(path: Path) -> dict:
    """Parse a Tux Paint .dat options file.

    Lines are either a bare word (`rotate`, `noflip`, `colorable`, ...) or a
    key/value pair written `key=value` or `key value`. `#` starts a comment.
    """
    opts: dict = {}
    if not path.is_file():
        return opts
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" in line:
            key, _, val = line.partition("=")
            opts[key.strip().lower()] = val.strip()
        else:
            parts = line.split(None, 1)
            if len(parts) == 2:
                opts[parts[0].lower()] = parts[1].strip()
            else:
                opts[parts[0].lower()] = True
    return opts


def parse_scale(value) -> float:
    """Scale factors accept `2.5`, `40%`, `5/2` and `2:5` (all documented forms)."""
    if value is None or value is True:
        return 1.0
    text = str(value).strip().rstrip("%")
    try:
        if "/" in text:
            a, b = text.split("/", 1)
            return float(a) / float(b)
        if ":" in text:
            a, b = text.split(":", 1)
            return float(a) / float(b)
        num = float(text)
    except (ValueError, ZeroDivisionError):
        raise AssetError(f"unreadable scale value: {value!r}")
    return num / 100.0 if str(value).strip().endswith("%") else num


def parse_desc(path: Path) -> tuple[str, dict]:
    """First line is the description; later `lang.utf8=text` lines are translations."""
    if not path.is_file():
        return "", {}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return "", {}
    default = lines[0].strip()
    translations = {}
    for line in lines[1:]:
        m = re.match(r"^([A-Za-z_@]+)\.utf8=(.*)$", line)
        if m:
            translations[m.group(1)] = m.group(2)
    return default, translations


def write_desc(path: Path, default: str, translations: dict | None = None) -> None:
    lines = [default]
    for lang, text in (translations or {}).items():
        lines.append(f"{lang}.utf8={text}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_dat(path: Path, opts: list[str]) -> None:
    path.write_text("\n".join(opts) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------- reads


def _describe_image(path: Path) -> dict:
    try:
        with Image.open(path) as im:
            return {"width": im.width, "height": im.height, "mode": im.mode,
                    "has_alpha": im.mode in ("RGBA", "LA") or "transparency" in im.info}
    except Exception as exc:  # unreadable image should not break a listing
        return {"width": None, "height": None, "mode": None, "error": str(exc)}


def list_brushes(data: Path, home: Path) -> list[dict]:
    seen: dict[str, dict] = {}
    for d in search_dirs("brushes", data, home):
        for path in sorted(d.iterdir()):
            if path.suffix.lower() not in BRUSH_EXT or not path.is_file():
                continue
            opts = parse_dat(path.with_suffix(".dat"))
            desc, _ = parse_desc(path.with_suffix(".txt"))
            frames = opts.get("frames")
            entry = {
                "name": path.stem,
                "path": str(path),
                "from": "personal" if d.parent == home else "system",
                "description": desc,
                "spacing": int(opts["spacing"]) if str(opts.get("spacing", "")).isdigit() else None,
                "frames": int(frames) if str(frames or "").isdigit() else 1,
                "rotate": bool(opts.get("rotate")),
                "directional": bool(opts.get("directional")),
                "chaotic": bool(opts.get("chaotic")),
                "random_frames": bool(opts.get("random")),
                **_describe_image(path),
            }
            seen.setdefault(path.stem, entry)
    return sorted(seen.values(), key=lambda e: e["name"])


def _stamp_stem(path: Path) -> str:
    stem = path.stem
    for suffix in ("_mirror_flip", "_mirror", "_flip"):
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def list_stamps(data: Path, home: Path, category: str | None = None,
                search: str | None = None) -> list[dict]:
    found: dict[tuple[str, str], dict] = {}
    for root in search_dirs("stamps", data, home):
        for dirpath, _dirnames, filenames in os.walk(root):
            here = Path(dirpath)
            for fname in sorted(filenames):
                p = here / fname
                if p.suffix.lower() not in STAMP_IMAGE_EXT:
                    continue
                stem = _stamp_stem(p)
                if stem != p.stem:  # a _mirror/_flip variant, not its own stamp
                    continue
                rel = here.relative_to(root).as_posix()
                rel = "" if rel == "." else rel
                key = (rel, stem)
                if key in found:
                    continue
                desc, translations = parse_desc(here / f"{stem}.txt")
                opts = parse_dat(here / f"{stem}.dat")
                found[key] = {
                    "name": stem,
                    "category": rel,
                    "path": str(p),
                    "from": "personal" if root.parent == home else "system",
                    "description": desc,
                    "translations": len(translations),
                    "scale": parse_scale(opts.get("scale")),
                    "colorable": bool(opts.get("colorable")),
                    "tintable": bool(opts.get("tintable")),
                    "tinter": opts.get("tinter") if isinstance(opts.get("tinter"), str) else None,
                    "noflip": bool(opts.get("noflip")),
                    "nomirror": bool(opts.get("nomirror")),
                    "sound": (here / f"{stem}.ogg").is_file() or (here / f"{stem}.wav").is_file(),
                    "vector": p.suffix.lower() == ".svg",
                    **( _describe_image(p) if p.suffix.lower() == ".png"
                        else {"width": None, "height": None, "mode": "svg", "has_alpha": True} ),
                }
    rows = sorted(found.values(), key=lambda e: (e["category"], e["name"]))
    if category:
        want = category.strip("/").lower()
        rows = [r for r in rows if r["category"].lower() == want
                or r["category"].lower().startswith(want + "/")]
    if search:
        q = search.lower()
        rows = [r for r in rows if q in r["name"].lower() or q in r["description"].lower()]
    return rows


def list_fonts(data: Path, home: Path) -> list[dict]:
    rows = []
    for d in search_dirs("fonts", data, home):
        for path in sorted(d.glob("*.ttf")):
            rows.append({"name": path.stem, "path": str(path),
                         "from": "personal" if d.parent == home else "system"})
    return rows


def list_starters(data: Path, home: Path) -> list[dict]:
    rows = []
    for d in search_dirs("starters", data, home):
        for path in sorted(d.iterdir()):
            if path.suffix.lower() not in IMAGE_EXT or not path.is_file():
                continue
            if path.stem.endswith("-back"):
                continue
            title, _ = parse_desc(path.with_suffix(".txt"))
            opts = parse_dat(path.with_suffix(".dat"))
            back = path.with_name(f"{path.stem}-back{path.suffix}")
            rows.append({
                "name": path.stem, "path": str(path), "title": title,
                "from": "personal" if d.parent == home else "system",
                "has_background": back.is_file(),
                "allowscale": opts.get("allowscale"), "background": opts.get("background"),
                "gravity": opts.get("gravity"),
            })
    return rows


def list_templates(data: Path, home: Path) -> list[dict]:
    rows = []
    for d in search_dirs("templates", data, home):
        for path in sorted(d.iterdir()):
            if path.suffix.lower() not in IMAGE_EXT or not path.is_file():
                continue
            opts = parse_dat(path.with_suffix(".dat"))
            rows.append({"name": path.stem, "path": str(path),
                         "from": "personal" if d.parent == home else "system",
                         "allowscale": opts.get("allowscale"), "gravity": opts.get("gravity")})
    return rows


# --------------------------------------------------------------------- writes


def _check_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name or ""):
        raise AssetError(
            f"bad asset name {name!r}: use letters, digits, dot, dash or underscore, "
            "starting with a letter or digit (Tux Paint builds filenames from it)"
        )
    return name


def _open_png(src: str | Path) -> Image.Image:
    path = Path(src).expanduser()
    if not path.is_file():
        raise AssetError(f"image not found: {path}")
    try:
        im = Image.open(path)
        im.load()
    except Exception as exc:
        raise AssetError(f"cannot read image {path}: {exc}")
    return im


def _alpha_report(im: Image.Image) -> list[str]:
    warnings = []
    if im.mode not in ("RGBA", "LA"):
        warnings.append(
            f"image has no alpha channel (mode {im.mode}); Tux Paint uses alpha for the "
            "shape, so without it the asset stamps as a solid rectangle"
        )
    else:
        alpha = im.convert("RGBA").getchannel("A")
        lo, hi = alpha.getextrema()
        if lo == 255:
            warnings.append("alpha channel is fully opaque; Tux Paint will draw a solid rectangle")
    return warnings


def add_brush(image: str, name: str, *, data: Path, home: Path, description: str | None = None,
              sizes: list[int] | None = None, spacing: int | None = None, rotate: bool = False,
              frames: int | None = None, directional: bool = False, chaotic: bool = False,
              random_frames: bool = False, overwrite: bool = False) -> dict:
    """Write <name>.png (plus optional size variants, .txt and .dat) into ~/.tuxpaint/brushes."""
    name = _check_name(name)
    im = _open_png(image)
    warnings = _alpha_report(im)
    out = home / "brushes"
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.png"
    if target.exists() and not overwrite:
        raise AssetError(f"brush already exists: {target} (pass --overwrite to replace)")
    created = []
    im.save(target)
    created.append(str(target))

    for size in sizes or []:
        if size < 1:
            raise AssetError(f"size variant must be a positive pixel count, got {size}")
        # a brush size is its height: that is the axis Tux Paint's spacing rule uses
        # (default spacing is brush height / 4)
        scale = size / max(1, im.height)
        w = max(1, round(im.width * scale))
        h = max(1, round(im.height * scale))
        variant = out / f"{name}_{size}.png"
        im.resize((w, h), Image.LANCZOS).save(variant)
        created.append(str(variant))

    if description:
        write_desc(out / f"{name}.txt", description)
        created.append(str(out / f"{name}.txt"))

    opts = []
    if spacing:
        opts.append(f"spacing={int(spacing)}")
    if frames and frames > 1:
        opts.append(f"frames={int(frames)}")
        if random_frames:
            opts.append("random")
    if directional:
        opts.append("directional")
    if rotate:
        opts.append("rotate")
    if chaotic:
        opts.append("chaotic")
    if opts:
        write_dat(out / f"{name}.dat", opts)
        created.append(str(out / f"{name}.dat"))

    return {"name": name, "directory": str(out), "created": created, "warnings": warnings}


def add_stamp(image: str, name: str, description: str, *, data: Path, home: Path,
              category: str = "mine", scale: float | None = None, colorable: bool = False,
              tintable: bool = False, tinter: str | None = None, noflip: bool = False,
              nomirror: bool = False, overwrite: bool = False) -> dict:
    """Write <name>.png, <name>.txt and <name>.dat into ~/.tuxpaint/stamps/<category>."""
    name = _check_name(name)
    if not description or not description.strip():
        raise AssetError("a stamp needs a description; it is what Tux Paint shows the user")
    im = _open_png(image)
    warnings = _alpha_report(im)
    cat = (category or "mine").strip("/")
    for part in cat.split("/"):
        _check_name(part)
    out = home / "stamps" / cat
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.png"
    if target.exists() and not overwrite:
        raise AssetError(f"stamp already exists: {target} (pass --overwrite to replace)")
    im.save(target)
    write_desc(out / f"{name}.txt", description.strip())
    created = [str(target), str(out / f"{name}.txt")]

    opts = []
    if colorable:
        opts.append("colorable")
    if tintable:
        opts.append("tintable")
    if tinter:
        if tinter not in ("normal", "narrow", "anyhue", "vector"):
            raise AssetError("tinter must be one of: normal, narrow, anyhue, vector")
        opts.append(f"tinter={tinter}")
    if noflip:
        opts.append("noflip")
    if nomirror:
        opts.append("nomirror")
    if scale:
        opts.append(f"scale {scale:g}")
    if opts:
        write_dat(out / f"{name}.dat", opts)
        created.append(str(out / f"{name}.dat"))

    return {"name": name, "category": cat, "directory": str(out), "created": created,
            "warnings": warnings}


def add_starter(image: str, name: str, *, data: Path, home: Path, title: str | None = None,
                back: str | None = None, allowscale: str | None = None,
                background: str | None = None, gravity: str | None = None,
                overwrite: bool = False) -> dict:
    """Write a starter image (optionally with a -back background) into ~/.tuxpaint/starters."""
    name = _check_name(name)
    im = _open_png(image)
    warnings = _alpha_report(im) if not back else []
    out = home / "starters"
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.png"
    if target.exists() and not overwrite:
        raise AssetError(f"starter already exists: {target} (pass --overwrite to replace)")
    im.save(target)
    created = [str(target)]

    if back:
        bim = _open_png(back)
        bpath = out / f"{name}-back.png"
        bim.save(bpath)
        created.append(str(bpath))
        if bim.size != im.size:
            warnings.append(
                f"overlay is {im.width}x{im.height} but background is {bim.width}x{bim.height}; "
                "Tux Paint scales each to the canvas separately"
            )

    if title:
        write_desc(out / f"{name}.txt", title.strip())
        created.append(str(out / f"{name}.txt"))

    opts = []
    if allowscale:
        if allowscale not in ("none", "horizontal", "vertical", "both"):
            raise AssetError("allowscale must be one of: none, horizontal, vertical, both")
        opts.append(f"allowscale={allowscale}")
    if background:
        opts.append(f"background={background}")
    if gravity:
        allowed = {"center", "top", "bottom", "left", "right", "top-left", "top-right",
                   "bottom-left", "bottom-right"}
        if gravity not in allowed:
            raise AssetError(f"gravity must be one of: {', '.join(sorted(allowed))}")
        opts.append(f"gravity={gravity}")
    if opts:
        write_dat(out / f"{name}.dat", opts)
        created.append(str(out / f"{name}.dat"))

    return {"name": name, "directory": str(out), "created": created, "warnings": warnings}


def where(explicit_data: str | None = None, explicit_home: str | None = None) -> dict:
    data = data_dir(explicit_data)
    home = home_dir(explicit_home)
    return {
        "data_dir": str(data),
        "home_dir": str(home),
        "savedir": str(savedir(home)),
        "counts": {
            "brushes": len(list_brushes(data, home)),
            "stamps": len(list_stamps(data, home)),
            "fonts": len(list_fonts(data, home)),
            "starters": len(list_starters(data, home)),
            "templates": len(list_templates(data, home)),
        },
    }


def copy_into_savedir(png: Path, home: Path) -> Path:
    """Copy a rendered picture into Tux Paint's saved directory so Open lists it."""
    target_dir = savedir(home)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / png.name
    shutil.copy2(png, target)
    return target
