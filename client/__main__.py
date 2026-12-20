"""CLI module entrypoint (`uv run python -m client` / `uv run boardgame-client`)."""

import argparse
import asyncio
import sys

from colorama import just_fix_windows_console

from protocol import DEFAULT_PORT
from .cli import BoardGameCLI


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Online TUI Board Game Client")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Server IP/hostname (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Server port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--name",
        default=None,
        help="Player username (1-15 chars, no spaces)",
    )
    return parser.parse_args()


def main() -> int:
    just_fix_windows_console()
    args = parse_args()
    name = args.name
    if not name:
        try:
            name = input("Enter your username (1-15 chars): ").strip()
        except EOFError:
            return 1
    name = "_".join(name.split())
    if not name:
        print("Username cannot be empty.")
        return 1

    cli = BoardGameCLI(host=args.host, port=args.port, username=name)
    try:
        return asyncio.run(cli.run())
    except KeyboardInterrupt:
        print("\nBye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())
