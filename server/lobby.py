"""Central lobby manager: authentication, room lifecycle, chat, and admin actions."""

import asyncio
import logging
import time
from typing import Any, Dict, Optional

from engine import GAME_REGISTRY, RuleError
from protocol import (
    ERR_AUTH,
    ERR_FULL,
    ERR_INTERNAL,
    ERR_INVALID_REQ,
    ERR_LOCKED,
    ERR_NOT_FOUND,
    ERR_ROOM_STATE,
    ERR_RULE,
    ERR_VERSION,
    PROTOCOL_VERSION,
)
from .room import Room, RoomStatus
from .session import ClientSession

logger = logging.getLogger("server.lobby")


class LobbyManager:
    """Single-event-loop coordinator for all sessions and game rooms."""

    def __init__(
        self,
        max_players: int = 30,
        max_rooms: int = 30,
        default_rooms: int = 4,
        default_game: str = "Splendor",
        turn_timeout_override: Optional[int] = None,
    ) -> None:
        self.max_players = max_players
        self.max_rooms = max_rooms
        self.turn_timeout_override = turn_timeout_override
        self.sessions: Dict[str, ClientSession] = {}
        self.rooms: Dict[int, Room] = {}
        self._next_room_id = 0
        self.locked = False
        self.total_attempts = 0
        self.total_logins = 0
        self.started_at = time.monotonic()

        for _ in range(default_rooms):
            self._create_room(default_game)

    def _create_room(self, game_name: str) -> Room:
        engine = GAME_REGISTRY.get(game_name)
        room_id = self._next_room_id
        self._next_room_id += 1
        room = Room(
            room_id=room_id,
            engine=engine,
            turn_timeout_override=self.turn_timeout_override,
        )
        self.rooms[room_id] = room
        return room

    def lobby_snapshot(self) -> Dict[str, Any]:
        return {
            "players": [s.to_summary() for s in self.sessions.values()],
            "rooms": [r.to_summary() for r in self.rooms.values()],
            "games": GAME_REGISTRY.list_specs(),
        }

    async def handle_request(
        self,
        session: ClientSession,
        req: Dict[str, Any],
    ) -> None:
        req_id = str(req.get("id", ""))
        action = str(req.get("action", ""))
        data = req.get("data")
        if not isinstance(data, dict):
            await session.reply_error(req_id, ERR_INVALID_REQ, "'data' must be an object")
            return

        if action == "auth.login":
            await self._handle_login(session, req_id, data)
            return

        if session.name is None:
            await session.reply_error(req_id, ERR_AUTH, "Authenticate with 'auth.login' first")
            return

        handlers = {
            "ping": self._handle_ping,
            "lobby.state": self._handle_lobby_state,
            "room.create": self._handle_room_create,
            "room.join": self._handle_room_join,
            "room.leave": self._handle_room_leave,
            "room.info": self._handle_room_info,
            "room.config": self._handle_room_config,
            "room.ready": self._handle_room_ready,
            "game.action": self._handle_game_action,
            "chat.send": self._handle_chat,
        }
        handler = handlers.get(action)
        if handler is None:
            await session.reply_error(req_id, ERR_INVALID_REQ, f"Unknown action '{action}'")
            return

        try:
            await handler(session, req_id, data)
        except RuleError as exc:
            await session.reply_error(req_id, ERR_RULE, str(exc))
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception("Unhandled error on action '%s' from %s", action, session.name)
            await session.reply_error(req_id, ERR_INTERNAL, f"Internal server error: {exc}")

    async def disconnect(self, session: ClientSession) -> None:
        name = session.name
        if name is not None and self.sessions.get(name) is session:
            self.sessions.pop(name, None)
            if session.room_id is not None and session.room_id in self.rooms:
                await self.rooms[session.room_id].remove_player(name, reason="disconnected from")
            logger.info("Player '%s' disconnected", name)
        await session.close()

    # ------------------------------------------------------------------
    # Client request handlers
    # ------------------------------------------------------------------

    async def _handle_login(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        self.total_attempts += 1
        if session.name is not None:
            await session.reply_error(req_id, ERR_AUTH, "Already logged in")
            return

        version = str(data.get("version", ""))
        if version != PROTOCOL_VERSION:
            await session.reply_error(
                req_id,
                ERR_VERSION,
                f"Protocol mismatch: client={version}, server={PROTOCOL_VERSION}",
            )
            return

        if self.locked:
            await session.reply_error(req_id, ERR_LOCKED, "Server is currently locked")
            return

        if len(self.sessions) >= self.max_players:
            await session.reply_error(
                req_id,
                ERR_FULL,
                f"Server is full (max {self.max_players} players)",
            )
            return

        name = str(data.get("name", "")).strip()
        if not name or len(name) > 15 or any(ch.isspace() for ch in name):
            await session.reply_error(
                req_id,
                ERR_AUTH,
                "Username must be 1-15 non-whitespace characters",
            )
            return
        if name in self.sessions:
            await session.reply_error(req_id, ERR_AUTH, f"Username '{name}' is already online")
            return

        session.name = name
        self.sessions[name] = session
        self.total_logins += 1
        logger.info("Player '%s' logged in from %s", name, session.stream.peername)

        await session.reply(
            req_id,
            {
                "name": name,
                "lobby": self.lobby_snapshot(),
            },
        )

    async def _handle_ping(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        await session.reply(req_id, {"ts": time.time()})

    async def _handle_lobby_state(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        await session.reply(req_id, self.lobby_snapshot())

    async def _handle_room_create(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        if session.in_game:
            await session.reply_error(req_id, ERR_ROOM_STATE, "Leave your active game first")
            return
        if len(self.rooms) >= self.max_rooms:
            await session.reply_error(req_id, ERR_FULL, f"Max rooms ({self.max_rooms}) reached")
            return

        game_name = str(data.get("game", "Splendor")).strip() or "Splendor"
        try:
            GAME_REGISTRY.get(game_name)
        except KeyError as exc:
            await session.reply_error(req_id, ERR_NOT_FOUND, str(exc))
            return

        if session.room_id is not None and session.room_id in self.rooms:
            await self.rooms[session.room_id].remove_player(session.name)  # type: ignore[arg-type]

        room = self._create_room(game_name)
        await room.add_player(session)
        await session.reply(req_id, {"room": room.to_summary()})

    async def _handle_room_join(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        if session.in_game:
            await session.reply_error(req_id, ERR_ROOM_STATE, "Cannot switch rooms during a game")
            return

        try:
            room_id = int(data.get("room_id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            await session.reply_error(req_id, ERR_INVALID_REQ, "'room_id' must be an integer")
            return

        room = self.rooms.get(room_id)
        if room is None:
            await session.reply_error(req_id, ERR_NOT_FOUND, f"Room #{room_id} does not exist")
            return
        if room.status != RoomStatus.WAITING:
            await session.reply_error(req_id, ERR_ROOM_STATE, f"Room #{room_id} is already in game")
            return
        if session.room_id == room_id:
            await session.reply(req_id, {"room": room.to_summary()})
            return
        if room.is_full:
            await session.reply_error(req_id, ERR_FULL, f"Room #{room_id} is full")
            return

        if session.room_id is not None and session.room_id in self.rooms:
            await self.rooms[session.room_id].remove_player(session.name)  # type: ignore[arg-type]

        await room.add_player(session)
        await session.reply(req_id, {"room": room.to_summary()})

    async def _handle_room_leave(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        if session.room_id is None:
            await session.reply_error(req_id, ERR_ROOM_STATE, "You are not in any room")
            return
        prev_id = session.room_id
        room = self.rooms.get(prev_id)
        if room is not None:
            await room.remove_player(session.name, reason="left")  # type: ignore[arg-type]
        await session.reply(req_id, {"left_room_id": prev_id, "lobby": self.lobby_snapshot()})

    async def _handle_room_info(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        raw_id = data.get("room_id", session.room_id)
        if raw_id is None:
            await session.reply_error(req_id, ERR_ROOM_STATE, "Specify a room_id or join a room first")
            return
        try:
            room_id = int(raw_id)
        except (TypeError, ValueError):
            await session.reply_error(req_id, ERR_INVALID_REQ, "'room_id' must be an integer")
            return
        room = self.rooms.get(room_id)
        if room is None:
            await session.reply_error(req_id, ERR_NOT_FOUND, f"Room #{room_id} does not exist")
            return
        await session.reply(req_id, {"room": room.to_summary()})

    async def _handle_room_config(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        if session.room_id is None:
            await session.reply_error(req_id, ERR_ROOM_STATE, "Join a room before changing settings")
            return
        room = self.rooms[session.room_id]
        if room.status != RoomStatus.WAITING:
            await session.reply_error(
                req_id,
                ERR_ROOM_STATE,
                "Settings can only be changed before the game starts",
            )
            return
        settings = data.get("settings")
        if not isinstance(settings, dict) or not settings:
            await session.reply_error(req_id, ERR_INVALID_REQ, "'settings' must be a non-empty object")
            return
        applied = await room.update_config(session, settings)
        await session.reply(
            req_id,
            {
                "applied": applied,
                "room": room.to_summary(),
            },
        )

    async def _handle_room_ready(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        if session.room_id is None:
            await session.reply_error(req_id, ERR_ROOM_STATE, "Join a room before toggling ready")
            return
        room = self.rooms[session.room_id]
        if room.status != RoomStatus.WAITING:
            await session.reply_error(req_id, ERR_ROOM_STATE, "Game has already started")
            return
        is_ready = await room.toggle_ready(session.name)  # type: ignore[arg-type]
        await session.reply(
            req_id,
            {
                "ready": is_ready,
                "room": room.to_summary(),
            },
        )

    async def _handle_game_action(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        if session.room_id is None or not session.in_game:
            await session.reply_error(req_id, ERR_ROOM_STATE, "You are not in an active game")
            return
        room = self.rooms[session.room_id]
        if room.status != RoomStatus.PLAYING:
            await session.reply_error(req_id, ERR_ROOM_STATE, "Room is not currently playing")
            return
        action = data.get("action")
        if not isinstance(action, dict):
            await session.reply_error(req_id, ERR_INVALID_REQ, "'action' payload must be an object")
            return

        events = await room.apply_player_action(session.name, action)  # type: ignore[arg-type]
        await session.reply(
            req_id,
            {"events": [e.to_dict() for e in events]},
        )

    async def _handle_chat(
        self,
        session: ClientSession,
        req_id: str,
        data: Dict[str, Any],
    ) -> None:
        text = str(data.get("message", "")).strip()
        if not text:
            await session.reply_error(req_id, ERR_INVALID_REQ, "Chat message cannot be empty")
            return

        target = data.get("to")
        if target:
            target_name = str(target).strip()
            recipient = self.sessions.get(target_name)
            if recipient is None:
                await session.reply_error(req_id, ERR_NOT_FOUND, f"Player '{target_name}' is offline")
                return
            payload = {"scope": "whisper", "from": session.name, "to": target_name, "message": text}
            await recipient.push("chat.message", payload)
            if recipient is not session:
                await session.push("chat.message", payload)
            await session.reply(req_id, {"delivered": True})
            return

        if session.room_id is not None and session.room_id in self.rooms:
            room = self.rooms[session.room_id]
            await room.broadcast(
                "chat.message",
                {
                    "scope": f"room#{room.room_id}",
                    "from": session.name,
                    "message": text,
                },
            )
        else:
            lobby_peers = [s for s in self.sessions.values() if s.room_id is None]
            await asyncio.gather(
                *(
                    s.push(
                        "chat.message",
                        {"scope": "lobby", "from": session.name, "message": text},
                    )
                    for s in lobby_peers
                ),
                return_exceptions=True,
            )
        await session.reply(req_id, {"delivered": True})

    # ------------------------------------------------------------------
    # Admin operations (executed in the same asyncio loop)
    # ------------------------------------------------------------------

    async def kick_player(self, name: str) -> bool:
        session = self.sessions.get(name)
        if session is None:
            return False
        await session.close(reason="Kicked by server administrator")
        await self.disconnect(session)
        return True

    async def kick_all(self, reason: str = "Server reset/shutdown") -> None:
        for session in list(self.sessions.values()):
            await session.close(reason=reason)
            await self.disconnect(session)

    async def shutdown(self) -> None:
        self.locked = True
        for room in self.rooms.values():
            room.close()
        await self.kick_all(reason="Server is shutting down")

    def format_report(self) -> str:
        uptime = int(time.monotonic() - self.started_at)
        mins, secs = divmod(uptime, 60)
        hours, mins = divmod(mins, 60)
        lines = [
            f"Online players: {len(self.sessions)}/{self.max_players} | Locked: {self.locked}",
            f"Connections: {self.total_logins} logged in / {self.total_attempts} attempted",
            f"Uptime: {hours}h {mins}m {secs}s",
            "Players:",
        ]
        if not self.sessions:
            lines.append("  (none)")
        for idx, s in enumerate(self.sessions.values(), 1):
            room_tag = f" (Room #{s.room_id})" if s.room_id is not None else ""
            lines.append(f"  {idx}. {s.name} [{s.status_label}]{room_tag}")
        lines.append("Rooms:")
        for r in self.rooms.values():
            lines.append(
                f"  Room #{r.room_id} [{r.engine.name}] - {r.status.value} "
                f"({len(r.sessions)}/{r.engine.max_players})"
            )
        return "\n".join(lines)
