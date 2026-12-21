"""Interactive Textual TUI frontend package (decoupled from BoardGameCLI)."""

from .app import BoardGameTUIApp, run_tui
from .base import GameActionRequested, GameTUIWidget, TUI_GAME_REGISTRY
from . import splendor  # noqa: F401 - registers SplendorTUIView

__all__ = [
    "BoardGameTUIApp",
    "GameActionRequested",
    "GameTUIWidget",
    "TUI_GAME_REGISTRY",
    "run_tui",
]
