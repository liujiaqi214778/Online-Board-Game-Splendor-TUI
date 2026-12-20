"""Async TCP server lifecycle and optional interactive admin console."""

import asyncio
import logging
import socket
import sys
from typing import Optional

from protocol import DEFAULT_PORT, JsonStream, KIND_REQ, PROTOCOL_VERSION, ProtocolError
from .lobby import LobbyManager
from .session import ClientSession

logger = logging.getLogger("server.app")


def get_local_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("10.255.255.255", 1))
            return str(sock.getsockname()[0])
        except OSError:
            return "127.0.0.1"


class GameServer:
    """Pure-asyncio TCP game server wrapping LobbyManager."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = DEFAULT_PORT,
        lobby: Optional[LobbyManager] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.lobby = lobby or LobbyManager()
        self._server: Optional[asyncio.AbstractServer] = None
        self._stop_event: Optional[asyncio.Event] = None

    @property
    def bound_port(self) -> int:
        if self._server and self._server.sockets:
            return int(self._server.sockets[0].getsockname()[1])
        return self.port

    async def start(self) -> None:
        self._stop_event = asyncio.Event()
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.host,
            port=self.port,
        )
        logger.info(
            "Board Game Server (protocol v%s) listening on %s:%d (LAN IP: %s)",
            PROTOCOL_VERSION,
            self.host,
            self.bound_port,
            get_local_ip(),
        )

    async def stop(self) -> None:
        await self.lobby.shutdown()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if self._stop_event is not None:
            self._stop_event.set()

    async def serve(self, enable_admin_cli: bool = True) -> None:
        await self.start()
        assert self._stop_event is not None
        admin_task: Optional[asyncio.Task[None]] = None
        if enable_admin_cli and sys.stdin is not None and sys.stdin.isatty():
            admin_task = asyncio.create_task(self._admin_loop())
        try:
            await self._stop_event.wait()
        finally:
            if admin_task is not None and not admin_task.done():
                admin_task.cancel()
            await self.stop()

    async def attach_socket(self, sock: socket.socket) -> asyncio.Task[None]:
        """Attach an already-connected socket (e.g. socketpair in tests)."""
        reader, writer = await asyncio.open_connection(sock=sock)
        return asyncio.create_task(self._handle_client(reader, writer))

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        stream = JsonStream(reader, writer)
        session = ClientSession(stream)
        try:
            while not stream.is_closed:
                msg = await stream.recv()
                if msg is None:
                    break
                if msg.get("kind") != KIND_REQ:
                    continue
                if msg.get("action") == "auth.logout":
                    break
                await self.lobby.handle_request(session, msg)
        except ProtocolError as exc:
            logger.warning("Protocol error from %s: %s", stream.peername, exc)
        except Exception:  # pragma: no cover
            logger.exception("Unexpected error in client loop (%s)", stream.peername)
        finally:
            await self.lobby.disconnect(session)

    async def execute_admin_command(self, raw_line: str) -> str:
        parts = raw_line.strip().split()
        if not parts:
            return ""
        cmd, args = parts[0].lower(), parts[1:]

        if cmd == "help":
            return (
                "Admin commands: report | lock | unlock | kick <user...> | "
                "kickall | quit"
            )
        if cmd == "report":
            return self.lobby.format_report()
        if cmd == "lock":
            self.lobby.locked = True
            return "Server locked (new logins rejected)."
        if cmd == "unlock":
            self.lobby.locked = False
            return "Server unlocked."
        if cmd == "kick":
            if not args:
                return "Usage: kick <username...>"
            results = []
            for target in args:
                ok = await self.lobby.kick_player(target)
                results.append(f"Kicked {target}" if ok else f"No such user: {target}")
            return "; ".join(results)
        if cmd == "kickall":
            await self.lobby.kick_all(reason="Kicked by administrator")
            return "All online players kicked."
        if cmd in ("quit", "exit"):
            if self._stop_event is not None:
                self._stop_event.set()
            return "Shutting down server..."
        return f"Unknown admin command '{cmd}'. Type 'help' for commands."

    async def _admin_loop(self) -> None:
        loop = asyncio.get_running_loop()
        print("Type 'help' for server admin commands.")
        while self._stop_event is not None and not self._stop_event.is_set():
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:
                break
            output = await self.execute_admin_command(line)
            if output:
                print(output)
