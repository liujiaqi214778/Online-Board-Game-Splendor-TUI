"""Data structures and constants for the Splendor game engine."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

COLOR_NAMES: Tuple[str, ...] = ("white", "blue", "green", "red", "black")
COLOR_CODES: Tuple[str, ...] = ("W", "U", "G", "R", "B")
NUM_COLORS = 5
WINNING_SCORE = 15
MAX_RESERVED = 3
MAX_TOKENS = 10

COLOR_ALIASES: Dict[str, int] = {
    "0": 0,
    "w": 0,
    "white": 0,
    "1": 1,
    "u": 1,
    "blue": 1,
    "2": 2,
    "g": 2,
    "green": 2,
    "3": 3,
    "r": 3,
    "red": 3,
    "4": 4,
    "b": 4,
    "k": 4,
    "black": 4,
}

GOLD_ALIASES = {"y", "yellow", "gold", "joker", "5"}


class TurnPhase(str, Enum):
    MAIN = "MAIN"
    DISCARD_GEMS = "DISCARD_GEMS"
    CHOOSE_NOBLE = "CHOOSE_NOBLE"


@dataclass(frozen=True)
class Card:
    tier: int
    cost: Tuple[int, int, int, int, int]
    bonus: int  # 0..4 index into COLOR_NAMES
    points: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier,
            "cost": list(self.cost),
            "bonus": self.bonus,
            "points": self.points,
        }


@dataclass(frozen=True)
class ReservedCard:
    card: Card
    blind: bool = False


@dataclass(frozen=True)
class Noble:
    id: str
    cost: Tuple[int, int, int, int, int]
    points: int = 3

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "cost": list(self.cost),
            "points": self.points,
        }


@dataclass
class PlayerState:
    name: str
    gems: List[int] = field(default_factory=lambda: [0] * NUM_COLORS)
    gold: int = 0
    bonuses: List[int] = field(default_factory=lambda: [0] * NUM_COLORS)
    reserved: List[ReservedCard] = field(default_factory=list)
    nobles: List[Noble] = field(default_factory=list)
    score: int = 0
    purchased_count: int = 0

    @property
    def total_tokens(self) -> int:
        return sum(self.gems) + self.gold


@dataclass
class SplendorState:
    player_order: List[str]
    players: Dict[str, PlayerState]
    bank_gems: List[int]
    bank_gold: int
    decks: Dict[int, List[Card]]
    board: Dict[int, List[Card]]
    nobles: List[Noble]
    current_idx: int = 0
    round_num: int = 1
    winning_score: int = WINNING_SCORE
    phase: TurnPhase = TurnPhase.MAIN
    eligible_nobles: List[int] = field(default_factory=list)
    final_round: bool = False
    is_over: bool = False
    result: Optional[Dict[str, Any]] = None

    @property
    def current_player_id(self) -> Optional[str]:
        if self.is_over or not self.player_order:
            return None
        return self.player_order[self.current_idx]
