"""Core abstractions for server-authoritative turn/phase-based board games."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple


class RuleError(Exception):
    """Raised when a player's action violates game rules.

    Engines must guarantee state atomicity: raising RuleError must leave
    the game state unmodified.
    """


@dataclass
class DomainEvent:
    """Structured event emitted by a game engine during state transitions."""

    type: str
    message: str
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type,
            "message": self.message,
            "payload": self.payload,
        }


class GameEngine(ABC):
    """Pure, IO-free rules engine interface for a board game."""

    name: str = "BaseGame"
    min_players: int = 2
    max_players: int = 4
    turn_timeout_sec: int = 0  # 0 means unlimited (no turn time limit by default)

    def default_config(self) -> Dict[str, Any]:
        """Return default game-specific configuration parameters."""
        return {}

    def config_help(self) -> Dict[str, str]:
        """Return descriptions of configurable game-specific parameters."""
        return {}

    def parse_config_option(self, key: str, raw_value: Any) -> Tuple[str, Any]:
        """Validate and normalize a game-specific config key/value pair."""
        raise RuleError(f"Unknown setting '{key}' for {self.name}")

    @abstractmethod
    def setup(
        self,
        player_ids: Sequence[str],
        seed: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """Create and return an initial game state for the given players."""

    @abstractmethod
    def current_actors(self, state: Any) -> List[str]:
        """Return player IDs currently allowed/required to submit an action."""

    @abstractmethod
    def apply_action(
        self,
        state: Any,
        player_id: str,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        """Validate and apply an action atomically, returning emitted events."""

    @abstractmethod
    def handle_timeout(self, state: Any, player_id: str) -> List[DomainEvent]:
        """Apply a deterministic fallback action when an active player times out."""

    @abstractmethod
    def remove_player(self, state: Any, player_id: str) -> List[DomainEvent]:
        """Remove a disconnected/quitting player and advance or terminate the game."""

    @abstractmethod
    def get_view(
        self,
        state: Any,
        viewer_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return a JSON-serializable state view cropped for viewer_id."""

    @abstractmethod
    def is_over(self, state: Any) -> bool:
        """Return True if the game has reached a terminal state."""

    @abstractmethod
    def get_result(self, state: Any) -> Optional[Dict[str, Any]]:
        """Return final outcome summary once is_over(state) is True."""
