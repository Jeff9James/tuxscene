"""Command line interface: `tuxscene <command> ...`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import assets
from .assets import AssetError
from .effects import describe_effects
from .render import render_file, validate_names
from .scene import SceneError, parse


def _dirs(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-dir", help="Tux Paint system data dir (default: auto-detect)")
    parser.add_argument("--home", help="Tux Paint personal dir (default: ~/.tuxpaint)")


def _print(payload, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return
    if isinstance(payload, list):
        for row in payload:
            print("  ".join(str(v) for v in row) if isinstance(row, (list, tuple)) else row)
        return
    if isinstance(payload, dict):
        for key, value in payload.items():
            if isinstance(value, list):
                print(f"{key}:")
                for item in value:
                    print(f"  - {item}" if not isinstance(item, dict) else f"  - {item}")
            else:
                print(f"{key}: {value}")
        return
    print(payload)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tuxscene",
        description="Write Tux Paint pictures and assets from plain text, without launching Tux Paint.")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("render", help="render a scene file to PNG")
    r.add_argument("scene")
    r.add_argument("-o", "--out", help="output PNG (default: scene path with .png)")
    r.add_argument("--to-tuxpaint", action="store_true",
                   help="also copy the PNG into Tux Paint's saved directory")
    r.add_argument("--json", action="store_true")
    _dirs(r)

    c = sub.add_parser("check", help="validate a scene file without drawing it")
    c.add_argument("scene")
    c.add_argument("--json", action="store_true")
    _dirs(c)

    w = sub.add_parser("where", help="show the directories in use and what is installed")
    w.add_argument("--json", action="store_true")
    _dirs(w)

    for name, text in (("brushes", "list installed brushes"), ("stamps", "list installed stamps"),
                       ("fonts", "list installed fonts"), ("starters", "list installed starters"),
                       ("templates", "list installed templates"),
                       ("effects", "list effects the renderer can do")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--json", action="store_true")
        if name == "stamps":
            s.add_argument("--category", help="only this category, e.g. animals/mammals")
            s.add_argument("--search", help="substring match on name or description")
            s.add_argument("--limit", type=int, default=0, help="cap the rows printed")
        if name in ("brushes", "stamps", "fonts", "starters", "templates"):
            _dirs(s)

    b = sub.add_parser("brush", help="add a brush to the personal Tux Paint dir")
    bsub = b.add_subparsers(dest="action", required=True)
    ba = bsub.add_parser("add")
    ba.add_argument("image")
    ba.add_argument("--name", required=True)
    ba.add_argument("--desc", help="description Tux Paint shows when the brush is selected")
    ba.add_argument("--size", type=int, action="append", dest="sizes",
                    help="also write a variant this many pixels tall (repeatable)")
    ba.add_argument("--spacing", type=int, help="pixels between impressions (default: height/4)")
    ba.add_argument("--frames", type=int, help="animation frames laid out left to right")
    ba.add_argument("--random-frames", action="store_true")
    ba.add_argument("--rotate", action="store_true", help="turn the brush to follow the stroke")
    ba.add_argument("--directional", action="store_true", help="3x3 grid of compass shapes")
    ba.add_argument("--chaotic", action="store_true")
    ba.add_argument("--overwrite", action="store_true")
    ba.add_argument("--json", action="store_true")
    _dirs(ba)

    s = sub.add_parser("stamp", help="add a stamp to the personal Tux Paint dir")
    ssub = s.add_subparsers(dest="action", required=True)
    sa = ssub.add_parser("add")
    sa.add_argument("image")
    sa.add_argument("--name", required=True)
    sa.add_argument("--desc", required=True, help="description text Tux Paint displays")
    sa.add_argument("--category", default="mine", help="subdirectory, e.g. animals/mammals")
    sa.add_argument("--scale", type=float, help="initial size correction, e.g. 2.5")
    sa.add_argument("--colorable", action="store_true", help="drawn in the selected colour")
    sa.add_argument("--tintable", action="store_true", help="hue-shifted by the selected colour")
    sa.add_argument("--tinter", choices=["normal", "narrow", "anyhue", "vector"])
    sa.add_argument("--noflip", action="store_true")
    sa.add_argument("--nomirror", action="store_true")
    sa.add_argument("--overwrite", action="store_true")
    sa.add_argument("--json", action="store_true")
    _dirs(sa)

    st = sub.add_parser("starter", help="add a starter image to the personal Tux Paint dir")
    stsub = st.add_subparsers(dest="action", required=True)
    sta = stsub.add_parser("add")
    sta.add_argument("image")
    sta.add_argument("--name", required=True)
    sta.add_argument("--title", help="title shown in Tux Paint's New dialog")
    sta.add_argument("--back", help="background image written as <name>-back.png")
    sta.add_argument("--allowscale", choices=["none", "horizontal", "vertical", "both"])
    sta.add_argument("--background", help="fill colour outside the image, e.g. #ffffff")
    sta.add_argument("--gravity", choices=["center", "top", "bottom", "left", "right",
                                           "top-left", "top-right", "bottom-left", "bottom-right"])
    sta.add_argument("--overwrite", action="store_true")
    sta.add_argument("--json", action="store_true")
    _dirs(sta)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "render":
            out, summary = render_file(args.scene, args.out,
                                       data=getattr(args, "data_dir", None),
                                       home=getattr(args, "home", None))
            if args.to_tuxpaint:
                home = assets.home_dir(getattr(args, "home", None))
                saved = assets.copy_into_savedir(out, home)
                summary["tuxpaint_saved"] = str(saved)
            _print(summary, args.json)
            if not args.json:
                print(f"\nwrote {out} ({summary['bytes']} bytes, "
                      f"{summary['size'][0]}x{summary['size'][1]})")
            return 0

        if args.command == "check":
            path = Path(args.scene).expanduser()
            if not path.is_file():
                raise SceneError(f"scene file not found: {path}")
            scene = parse(path.read_text(encoding="utf-8"), source=str(path))
            payload = {"ok": True, "scene": str(path), "size": list(scene.size),
                       "commands": len(scene.commands),
                       "palette": {k: "#%02x%02x%02x" % v for k, v in scene.palette.items()}}
            try:
                problems = validate_names(scene, data=getattr(args, "data_dir", None),
                                          home=getattr(args, "home", None))
                payload["names_checked"] = True
            except AssetError as exc:
                problems = []
                payload["names_checked"] = False
                payload["note"] = f"asset names not checked: {exc}"
            if problems:
                payload["ok"] = False
                payload["problems"] = problems
                if args.json:
                    _print(payload, True)
                for problem in problems:
                    print(f"error: {path}:{problem}", file=sys.stderr)
                return 1
            _print(payload, args.json)
            if not args.json:
                print(f"ok: {len(scene.commands)} commands, canvas {scene.size[0]}x{scene.size[1]}"
                      + (", all names resolve" if payload["names_checked"] else ""))
            return 0

        data = assets.data_dir(getattr(args, "data_dir", None))
        home = assets.home_dir(getattr(args, "home", None))

        if args.command == "where":
            _print(assets.where(getattr(args, "data_dir", None), getattr(args, "home", None)), args.json)
            return 0

        if args.command == "brushes":
            rows = assets.list_brushes(data, home)
            if args.json:
                _print(rows, True)
            else:
                for r in rows:
                    flags = [f for f in ("rotate", "directional", "chaotic") if r[f]]
                    if r["frames"] > 1:
                        flags.append(f"{r['frames']} frames")
                    print(f"{r['name']:<28} {r['width']}x{r['height']:<5} {r['from']:<8} "
                          f"{' '.join(flags)}{'  # ' + r['description'] if r['description'] else ''}")
                print(f"\n{len(rows)} brushes")
            return 0

        if args.command == "stamps":
            rows = assets.list_stamps(data, home, args.category, args.search)
            if args.limit:
                rows = rows[: args.limit]
            if args.json:
                _print(rows, True)
            else:
                for r in rows:
                    dims = f"{r['width']}x{r['height']}" if r["width"] else "svg"
                    print(f"{r['category'] + '/' if r['category'] else ''}{r['name']:<24} "
                          f"{dims:<9} {r['from']:<8} {r['description'][:60]}")
                print(f"\n{len(rows)} stamps")
            return 0

        if args.command == "fonts":
            rows = assets.list_fonts(data, home)
            _print(rows if args.json else [f"{r['name']:<28} {r['from']}" for r in rows], args.json)
            if not args.json:
                print(f"\n{len(rows)} fonts")
            return 0

        if args.command == "starters":
            rows = assets.list_starters(data, home)
            if args.json:
                _print(rows, True)
            else:
                for r in rows:
                    print(f"{r['name']:<28} {r['from']:<8} {r['title'][:60]}")
                print(f"\n{len(rows)} starters")
            return 0

        if args.command == "templates":
            rows = assets.list_templates(data, home)
            _print(rows if args.json else [f"{r['name']:<28} {r['from']}" for r in rows], args.json)
            if not args.json:
                print(f"\n{len(rows)} templates")
            return 0

        if args.command == "effects":
            rows = describe_effects()
            if args.json:
                _print(rows, True)
            else:
                for r in rows:
                    opts = ", ".join(f"{k} ({v})" for k, v in r["options"].items()) or "no options"
                    print(f"{r['name']:<14} {opts}")
                    print(f"{'':<14} {r['source']}")
                print(f"\n{len(rows)} effects")
            return 0

        if args.command == "brush":
            result = assets.add_brush(args.image, args.name, data=data, home=home,
                                      description=args.desc, sizes=args.sizes,
                                      spacing=args.spacing, rotate=args.rotate,
                                      frames=args.frames, directional=args.directional,
                                      chaotic=args.chaotic, random_frames=args.random_frames,
                                      overwrite=args.overwrite)
            _print(result, args.json)
            return 0

        if args.command == "stamp":
            result = assets.add_stamp(args.image, args.name, args.desc, data=data, home=home,
                                      category=args.category, scale=args.scale,
                                      colorable=args.colorable, tintable=args.tintable,
                                      tinter=args.tinter, noflip=args.noflip,
                                      nomirror=args.nomirror, overwrite=args.overwrite)
            _print(result, args.json)
            return 0

        if args.command == "starter":
            result = assets.add_starter(args.image, args.name, data=data, home=home,
                                        title=args.title, back=args.back,
                                        allowscale=args.allowscale, background=args.background,
                                        gravity=args.gravity, overwrite=args.overwrite)
            _print(result, args.json)
            return 0

        raise SystemExit(f"unhandled command {args.command}")

    except SceneError as exc:
        print(f"error: {exc.render()}", file=sys.stderr)
        return 1
    except AssetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
