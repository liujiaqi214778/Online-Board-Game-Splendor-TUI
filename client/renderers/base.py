"""Base game renderer interface, ANSI width utilities, and lobby/room ASCII tables."""

from abc import ABC, abstractmethod
import re
from typing import Any, Dict, List, Optional, Type

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class CommandParseError(Exception):
    """Raised when user CLI input cannot be parsed into a game action."""


def visible_len(text: str) -> int:
    """Return printable column width after stripping ANSI escape codes."""
    return len(_ANSI_RE.sub("", text))


def pad_right(text: str, width: int) -> str:
    """Pad an ANSI-colored string with trailing spaces to an exact visible width."""
    pad = max(0, width - visible_len(text))
    return text + (" " * pad)


def box_line(content: str, width: int = 88) -> str:
    """Wrap content inside '| ... |' padded accurately to `width` total columns."""
    inner_width = width - 4
    return "| " + pad_right(content, inner_width) + " |"


def box_divider(width: int = 88, char: str = "-") -> str:
    return "+" + (char * (width - 2)) + "+"


class GameRenderer(ABC):
    """Client-side view formatter and CLI command translator for one game."""

    game_name: str = "BaseGame"

    @abstractmethod
    def render_board(self, view: Dict[str, Any], viewer_name: str) -> str:
        """Format a server-provided view dictionary as an ANSI terminal string."""

    @abstractmethod
    def parse_command(
        self,
        tokens: List[str],
        view: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Translate user CLI tokens into a structured game.action dict."""

    @abstractmethod
    def help_text(self) -> str:
        """Return concise command instructions for this game."""


class RendererRegistry:
    def __init__(self) -> None:
        self._renderers: Dict[str, GameRenderer] = {}

    def register(self, cls: Type[GameRenderer]) -> Type[GameRenderer]:
        inst = cls()
        self._renderers[inst.game_name.lower()] = inst
        return cls

    def get(self, game_name: str) -> GameRenderer:
        key = game_name.lower()
        if key not in self._renderers:
            raise KeyError(f"No client renderer registered for game '{game_name}'")
        return self._renderers[key]


RENDERER_REGISTRY = RendererRegistry()


def render_lobby_overview(
    lobby: Dict[str, Any],
    viewer_name: str,
    width: int = 88,
) -> str:
    """Render online players and rooms into a clean ASCII panel."""
    players = lobby.get("players") or []
    rooms = lobby.get("rooms") or []
    lines = [
        box_divider(width, "="),
        box_line(f"ONLINE BOARD GAME LOBBY  |  Logged in as: {viewer_name}", width),
        box_divider(width, "-"),
        box_line(f"Online Players ({len(players)}):", width),
    ]

    if not players:
        lines.append(box_line("  (no players online)", width))
    else:
        row_cells: List[str] = []
        for idx, p in enumerate(players, 1):
            tag = "*YOU*" if p.get("name") == viewer_name else ""
            room_info = f" #{p['room_id']}" if p.get("room_id") is not None else ""
            cell = f"{idx}. {p.get('name')} {tag} [{p.get('status')}{room_info}]"
            row_cells.append(pad_right(cell.strip(), (width - 6) // 2))
            if len(row_cells) == 2:
                lines.append(box_line("  ".join(row_cells), width))
                row_cells.clear()
        if row_cells:
            lines.append(box_line(row_cells[0], width))

    lines.append(box_divider(width, "-"))
    lines.append(box_line(f"Game Rooms ({len(rooms)}):", width))
    if not rooms:
        lines.append(box_line("  (no rooms available - use 'create' to open one)", width))
    else:
        for r in rooms:
            rid = r["room_id"]
            cnt = r["player_count"]
            mx = r["max_players"]
            st = r["status"]
            members = ", ".join(p["name"] for p in r.get("players", [])) or "(empty)"
            summary = f"Room #{rid:<2} | {r['game']:<10} | {st:<7} | {cnt}/{mx} | {members}"
            lines.append(box_line("  " + summary, width))

    lines.append(box_divider(width, "="))
    return "\n".join(lines)


def format_room_config(config: Dict[str, Any]) -> str:
    if not config:
        return "(default)"
    parts = []
    for k, v in config.items():
        if k == "turn_timeout":
            val_str = "Unlimited" if not v or int(v) <= 0 else f"{v}s"
        else:
            val_str = str(v)
        parts.append(f"{k}={val_str}")
    return ", ".join(parts)


def render_room_detail(room: Dict[str, Any], width: int = 88) -> str:
    """Render waiting-room seats, settings, and ready statuses."""
    rid = room["room_id"]
    cfg_str = format_room_config(room.get("config") or {})
    lines = [
        box_divider(width, "-"),
        box_line(
            f"Room #{rid} [{room['game']}] - Status: {room['status']} "
            f"({room['player_count']}/{room['max_players']}, min {room['min_players']} to start)",
            width,
        ),
        box_line(f"Settings: {cfg_str}  (use 'set <key> <val>' before game)", width),
        box_divider(width, "-"),
    ]
    players = room.get("players") or []
    if not players:
        lines.append(box_line("  (room is empty)", width))
    else:
        for idx, p in enumerate(players, 1):
            badge = "\033[32;1m[READY]\033[0m" if p.get("ready") else "\033[33m[WAITING]\033[0m"
            lines.append(box_line(f"  Seat {idx}: {p['name']:<16} {badge}", width))
    lines.append(box_divider(width, "-"))
    return "\n".join(lines)
