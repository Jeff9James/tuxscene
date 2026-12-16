"""tuxscene: write Tux Paint pictures and assets from plain text."""

__version__ = "0.1.0"

from .assets import AssetError, add_brush, add_starter, add_stamp, where
from .scene import Scene, SceneError, parse
from .render import render_file, render_scene

__all__ = ["AssetError", "Scene", "SceneError", "add_brush", "add_stamp", "add_starter",
           "parse", "render_file", "render_scene", "where", "__version__"]
