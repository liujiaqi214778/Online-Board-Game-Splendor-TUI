"""Plugin interface and message types for interactive Textual game views."""

from abc import abstractmethod
from typing import Any, Dict, Type

from textual.containers import VerticalScroll
from textual.message import Message


class GameActionRequested(Message):
    """Posted by a GameTUIWidget when the user triggers a game action."""

    def __init__(self, action: Dict[str, Any]) -> None:
        super().__init__()
        self.action = action


class GameTUIWidget(VerticalScroll):
    """Base interactive TUI board component for a specific game."""

    game_name: str = "BaseGame"

    @abstractmethod
    def update_game_view(self, view: Dict[str, Any], viewer_name: str) -> None:
        """Refresh widget state from a server-provided game view dictionary."""


class TUIGameRegistry:
    """Maps game names to their interactive Textual board widget classes."""

    def __init__(self) -> None:
        self._widgets: Dict[str, Type[GameTUIWidget]] = {}

    def register(self, cls: Type[GameTUIWidget]) -> Type[GameTUIWidget]:
        self._widgets[cls.game_name.lower()] = cls
        return cls

    def create(self, game_name: str) -> GameTUIWidget:
        key = game_name.lower()
        if key not in self._widgets:
            raise KeyError(f"No TUI widget registered for game '{game_name}'")
        return self._widgets[key](id="active-game-widget")


TUI_GAME_REGISTRY = TUIGameRegistry()
