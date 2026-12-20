"""Client-side TUI view renderers package."""

from .base import (
    CommandParseError,
    GameRenderer,
    RENDERER_REGISTRY,
    render_lobby_overview,
    render_room_detail,
)
from . import splendor  # noqa: F401 - registers SplendorRenderer

__all__ = [
    "CommandParseError",
    "GameRenderer",
    "RENDERER_REGISTRY",
    "render_lobby_overview",
    "render_room_detail",
]
