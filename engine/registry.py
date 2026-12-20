"""Plugin-style registry mapping game names to GameEngine instances."""

from typing import Dict, List, Type
from .base import GameEngine


class GameRegistry:
    """Registry of available GameEngine implementations."""

    def __init__(self) -> None:
        self._engines: Dict[str, GameEngine] = {}

    def register(self, cls: Type[GameEngine]) -> Type[GameEngine]:
        instance = cls()
        key = instance.name.lower()
        if key in self._engines:
            raise ValueError(f"Game '{instance.name}' is already registered")
        self._engines[key] = instance
        return cls

    def get(self, name: str) -> GameEngine:
        key = name.lower()
        if key not in self._engines:
            available = ", ".join(self.list_names())
            raise KeyError(f"Unknown game '{name}'. Available: [{available}]")
        return self._engines[key]

    def list_names(self) -> List[str]:
        return [eng.name for eng in self._engines.values()]

    def list_specs(self) -> List[Dict[str, object]]:
        return [
            {
                "name": eng.name,
                "min_players": eng.min_players,
                "max_players": eng.max_players,
                "turn_timeout_sec": eng.turn_timeout_sec,
            }
            for eng in self._engines.values()
        ]


GAME_REGISTRY = GameRegistry()
