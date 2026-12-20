"""CLI module entrypoint (`uv run python -m server` / `uv run boardgame-server`)."""

import argparse
import asyncio
import logging

from protocol import DEFAULT_PORT
from .app import GameServer
from .lobby import LobbyManager


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Online TUI Board Game Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Listen port (default: {DEFAULT_PORT})",
    )
    parser.add_argument("--max-players", type=int, default=30, help="Max concurrent players")
    parser.add_argument("--rooms", type=int, default=4, help="Initial Splendor rooms")
    parser.add_argument(
        "--turn-timeout",
        type=int,
        default=None,
        help="Override turn timeout in seconds (default: per-game setting)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    lobby = LobbyManager(
        max_players=args.max_players,
        default_rooms=args.rooms,
        turn_timeout_override=args.turn_timeout,
    )
    server = GameServer(host=args.host, port=args.port, lobby=lobby)
    try:
        asyncio.run(server.serve(enable_admin_cli=True))
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
