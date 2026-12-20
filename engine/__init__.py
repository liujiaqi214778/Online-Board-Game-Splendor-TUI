"""Pure game rules engine package."""

from .base import DomainEvent, GameEngine, RuleError
from .registry import GAME_REGISTRY
from . import splendor  # noqa: F401 - triggers registration

__all__ = [
    "DomainEvent",
    "GAME_REGISTRY",
    "GameEngine",
    "RuleError",
]
