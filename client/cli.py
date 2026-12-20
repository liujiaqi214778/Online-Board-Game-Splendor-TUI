"""Event-driven, command-oriented terminal session for the board game client."""

import asyncio
import sys
import threading
from typing import Any, Dict, List, Optional

from .net import NetworkClient, ServerError
from .renderers import (
    CommandParseError,
    GameRenderer,
    RENDERER_REGISTRY,
    render_lobby_overview,
    render_room_detail,
)


class BoardGameCLI:
    """Pure command-driven async CLI managing Lobby, Waiting Room, and In-Game states."""

    def __init__(self, host: str, port: int, username: str) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.net = NetworkClient(on_event=self._on_server_event)

        self.current_room: Optional[Dict[str, Any]] = None
        self.ready: bool = False
        self.active_game: Optional[str] = None
        self.renderer: Optional[GameRenderer] = None
        self.current_view: Optional[Dict[str, Any]] = None

        self._input_queue: asyncio.Queue[Optional[str]] = asyncio.Queue()
        self._running = False
        self._awaiting_input = False

    @property
    def prompt(self) -> str:
        if self.active_game and self.current_view is not None:
            turn = self.current_view.get("current_player")
            if turn == self.username and not self.current_view.get("is_over"):
                phase = self.current_view.get("phase", "MAIN")
                suffix = f" ({phase})" if phase != "MAIN" else ""
                return f"[{self.active_game} | \033[32;1mYOUR TURN{suffix}\033[0m] > "
            return f"[{self.active_game} | turn: {turn}] > "
        if self.current_room is not None:
            rid = self.current_room["room_id"]
            st = "READY" if self.ready else "WAITING"
            return f"[Room #{rid} | {self.username} ({st})] > "
        return f"[Lobby | {self.username}] > "

    def _emit(self, text: str, redraw_prompt: bool = True) -> None:
        if self._awaiting_input:
            sys.stdout.write("\r\033[K")
        sys.stdout.write(text + "\n")
        if redraw_prompt and self._running and self._awaiting_input:
            sys.stdout.write(self.prompt)
        sys.stdout.flush()

    async def run(self) -> int:
        print(f"Connecting to {self.host}:{self.port} as '{self.username}'...")
        try:
            await self.net.connect(self.host, self.port)
            login_data = await self.net.login(self.username)
        except (OSError, ConnectionError, ServerError) as exc:
            print(f"Connection/Login failed: {exc}")
            await self.net.close()
            return 1

        self._running = True
        print(render_lobby_overview(login_data["lobby"], self.username))
        print("Type 'help' to view available commands.")

        cleanup_reader = self._install_stdin_reader()
        try:
            while self._running and self.net.is_connected:
                self._awaiting_input = True
                sys.stdout.write(self.prompt)
                sys.stdout.flush()

                line = await self._input_queue.get()
                self._awaiting_input = False
                if line is None:
                    break
                line = line.strip()
                if not line:
                    continue
                await self._dispatch_line(line)
        finally:
            self._running = False
            self._awaiting_input = False
            cleanup_reader()
            await self.net.close()
        return 0

    def _install_stdin_reader(self):
        loop = asyncio.get_running_loop()
        try:
            fd = sys.stdin.fileno()
            loop.add_reader(fd, self._on_stdin_ready)
            return lambda: loop.remove_reader(fd)
        except (NotImplementedError, OSError, ValueError):
            def _thread_reader() -> None:
                while self._running:
                    line = sys.stdin.readline()
                    if not line:
                        loop.call_soon_threadsafe(self._input_queue.put_nowait, None)
                        break
                    loop.call_soon_threadsafe(self._input_queue.put_nowait, line)

            threading.Thread(target=_thread_reader, daemon=True).start()
            return lambda: None

    def _on_stdin_ready(self) -> None:
        line = sys.stdin.readline()
        if not line:
            self._input_queue.put_nowait(None)
        else:
            self._input_queue.put_nowait(line)

    # ------------------------------------------------------------------
    # Command dispatching
    # ------------------------------------------------------------------

    async def _dispatch_line(self, line: str) -> None:
        tokens = line.split()
        cmd = tokens[0].lower()
        args = tokens[1:]

        try:
            # Global commands across all modes
            if cmd in ("help", "h", "?"):
                self._show_help()
                return
            if cmd in ("chat", "say"):
                if not args:
                    print("Usage: chat <message>")
                    return
                await self.net.request("chat.send", {"message": " ".join(args)})
                return
            if cmd in ("send", "whisper", "w"):
                if len(args) < 2:
                    print("Usage: send <username> <message>")
                    return
                await self.net.request(
                    "chat.send",
                    {"to": args[0], "message": " ".join(args[1:])},
                )
                return
            if cmd == "exit":
                self._running = False
                return

            # In-game mode
            if self.active_game is not None and self.renderer is not None:
                await self._handle_game_command(cmd, args, tokens)
                return

            # Lobby & Waiting-room mode
            await self._handle_lobby_command(cmd, args)

        except CommandParseError as exc:
            print(f"[Syntax] {exc}")
        except ServerError as exc:
            print(f"[Rejected] {exc.message}")
        except ConnectionError as exc:
            print(f"[Disconnected] {exc}")
            self._running = False

    async def _handle_game_command(
        self,
        cmd: str,
        args: List[str],
        tokens: List[str],
    ) -> None:
        assert self.renderer is not None
        if cmd in ("board", "show"):
            if self.current_view is not None:
                print(self.renderer.render_board(self.current_view, self.username))
            return
        if cmd in ("leave", "quit"):
            res = await self.net.request("room.leave")
            self._clear_room_and_game()
            print("Left the game and returned to lobby.")
            print(render_lobby_overview(res["lobby"], self.username))
            return

        action = self.renderer.parse_command(tokens, self.current_view)
        await self.net.request("game.action", {"action": action})

    async def _handle_lobby_command(self, cmd: str, args: List[str]) -> None:
        if cmd in ("refresh", "ls", "players", "rooms", "groups"):
            snap = await self.net.request("lobby.state")
            print(render_lobby_overview(snap, self.username))
            return

        if cmd == "create":
            game_name = args[0] if args else "Splendor"
            res = await self.net.request("room.create", {"game": game_name})
            self._sync_room(res["room"])
            print(render_room_detail(res["room"]))
            return

        if cmd in ("join", "cd"):
            if not args:
                print("Usage: join/cd <room_id>")
                return
            if args[0] in ("..", "-", "/"):
                if self.current_room is not None:
                    await self._leave_current_room()
                else:
                    print("You are already in the lobby.")
                return
            try:
                room_id = int(args[0])
            except ValueError:
                print("Room ID must be an integer.")
                return
            if room_id < 0:
                if self.current_room is not None:
                    await self._leave_current_room()
                else:
                    print("You are already in the lobby.")
                return
            res = await self.net.request("room.join", {"room_id": room_id})
            self._sync_room(res["room"])
            print(render_room_detail(res["room"]))
            return

        if cmd in ("leave", "quit"):
            if self.current_room is not None:
                await self._leave_current_room()
            else:
                print("You are not in any room. Use 'exit' to disconnect.")
            return

        if cmd in ("set", "config"):
            await self._handle_room_config(args)
            return

        if cmd in ("info", "ginfo"):
            payload: Dict[str, Any] = {}
            if args:
                try:
                    payload["room_id"] = int(args[0])
                except ValueError:
                    print("Room ID must be an integer.")
                    return
            res = await self.net.request("room.info", payload)
            print(render_room_detail(res["room"]))
            return

        if cmd == "ready":
            res = await self.net.request("room.ready")
            self._sync_room(res["room"])
            return

        print(f"Unknown command '{cmd}'. Type 'help' for instructions.")

    async def _handle_room_config(self, args: List[str]) -> None:
        if self.current_room is None:
            print("Join a room first before viewing or changing room settings.")
            return

        if not args:
            res = await self.net.request("room.info", {})
            room = res["room"]
            self._sync_room(room)
            cfg = room.get("config") or {}
            help_map = room.get("config_help") or {}
            print(f"Room #{room['room_id']} Settings:")
            for k, v in cfg.items():
                disp = "Unlimited" if k == "turn_timeout" and (not v or int(v) <= 0) else str(v)
                desc = help_map.get(k, "")
                suffix = f"  ({desc})" if desc else ""
                print(f"  {k:<14} = {disp}{suffix}")
            print("Usage: set <key> <value>  (e.g. 'set timeout 60', 'set timeout off', 'set target_score 15')")
            return

        settings: Dict[str, Any] = {}
        if len(args) == 2 and "=" not in args[0]:
            settings[args[0]] = args[1]
        else:
            for token in args:
                if "=" not in token:
                    print("Usage: set <key> <value>  or  set <key1>=<val1> [key2=val2]")
                    return
                k, v = token.split("=", 1)
                settings[k] = v

        res = await self.net.request("room.config", {"settings": settings})
        self._sync_room(res["room"])
        print(render_room_detail(res["room"]))

    async def _leave_current_room(self) -> None:
        res = await self.net.request("room.leave")
        self._clear_room_and_game()
        print(f"Left Room #{res['left_room_id']}.")
        print(render_lobby_overview(res["lobby"], self.username))

    def _show_help(self) -> None:
        if self.active_game and self.renderer:
            print(self.renderer.help_text())
            return
        print(
            "\n".join(
                [
                    "Lobby & Room Commands:",
                    "  refresh / ls           Show online players and rooms",
                    "  create [game]          Create and join a new room (default: Splendor)",
                    "  join / cd <room_id>    Join a waiting room",
                    "  info [room_id]         Show seats, settings, and ready status of a room",
                    "  set [key value]        View or change room settings before game (e.g. 'set timeout 60')",
                    "  ready                  Toggle ready status (game starts when all ready)",
                    "  leave / quit           Leave current room back to lobby",
                    "  chat <msg>             Chat in current room (or lobby)",
                    "  send <user> <msg>      Send private message to an online player",
                    "  exit                   Disconnect and quit client",
                ]
            )
        )

    # ------------------------------------------------------------------
    # Server push event handling
    # ------------------------------------------------------------------

    async def _on_server_event(self, event: str, data: Dict[str, Any]) -> None:
        if event == "room.updated":
            room = data.get("room")
            if isinstance(room, dict):
                member_names = {p.get("name") for p in room.get("players", [])}
                if self.username in member_names:
                    self._sync_room(room)
            lines = []
            if data.get("notice"):
                lines.append(f"[Room] {data['notice']}")
            if isinstance(room, dict) and self.active_game is None:
                lines.append(render_room_detail(room))
            if lines:
                self._emit("\n".join(lines))
            return

        if event == "game.started":
            game_name = str(data.get("game", "Splendor"))
            self.active_game = game_name
            self.renderer = RENDERER_REGISTRY.get(game_name)
            timeout = int(data.get("turn_timeout_sec") or 0)
            timeout_label = f"{timeout}s" if timeout > 0 else "Unlimited"
            self._emit(
                f"\n\033[36;1m=== {game_name} Match Started! (Turn timeout: {timeout_label}) ===\033[0m",
                redraw_prompt=False,
            )
            return

        if event == "game.state":
            view = data.get("view")
            if not isinstance(view, dict):
                return
            game_name = str(data.get("game") or view.get("game") or "Splendor")
            if self.renderer is None:
                self.active_game = game_name
                self.renderer = RENDERER_REGISTRY.get(game_name)
            self.current_view = view

            out_lines: List[str] = []
            for ev in data.get("events") or []:
                if isinstance(ev, dict) and ev.get("message"):
                    out_lines.append(f"  * {ev['message']}")
            out_lines.append(self.renderer.render_board(view, self.username))
            self._emit("\n".join(out_lines))
            return

        if event == "game.timer_warning":
            secs = data.get("seconds_left", 10)
            self._emit(f"\033[33;1m[Timer] {secs} seconds remaining on your turn!\033[0m")
            return

        if event == "game.ended":
            result = data.get("result") or {}
            summary = result.get("summary", "Match ended.")
            self.active_game = None
            self.renderer = None
            self.current_view = None
            self.ready = False
            self._emit(f"\033[33;1m[Match Ended] {summary}\033[0m")
            return

        if event == "chat.message":
            scope = data.get("scope", "chat")
            sender = data.get("from", "?")
            msg = data.get("message", "")
            if scope == "whisper":
                target = data.get("to", "")
                self._emit(f"\033[35m[Whisper {sender} -> {target}]\033[0m {msg}")
            else:
                self._emit(f"\033[36m[{scope}] {sender}:\033[0m {msg}")
            return

        if event == "connection.lost":
            if self._running:
                reason = data.get("reason", "Connection closed")
                self._running = False
                self._emit(f"\n\033[31;1m[Disconnected] {reason}\033[0m", redraw_prompt=False)
                self._input_queue.put_nowait(None)

    def _sync_room(self, room: Dict[str, Any]) -> None:
        self.current_room = room
        for p in room.get("players", []):
            if p.get("name") == self.username:
                self.ready = bool(p.get("ready", False))
                break

    def _clear_room_and_game(self) -> None:
        self.current_room = None
        self.ready = False
        self.active_game = None
        self.renderer = None
        self.current_view = None
