"""Async room state machine and coroutine-based turn timer."""

import asyncio
from enum import Enum
import logging
from typing import Any, Callable, Dict, List, Optional

from engine import DomainEvent, GameEngine, RuleError
from .session import ClientSession

logger = logging.getLogger("server.room")


class RoomStatus(str, Enum):
    WAITING = "WAITING"
    PLAYING = "PLAYING"


class Room:
    """Manages players, ready state, active match, and turn timeout in one room."""

    def __init__(
        self,
        room_id: int,
        engine: GameEngine,
        turn_timeout_override: Optional[int] = None,
        on_state_change: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.room_id = room_id
        self.engine = engine
        default_timeout = (
            turn_timeout_override
            if turn_timeout_override is not None
            else engine.turn_timeout_sec
        )
        self.config: Dict[str, Any] = {
            "turn_timeout": default_timeout,
            **engine.default_config(),
        }
        self.status: RoomStatus = RoomStatus.WAITING
        self.sessions: Dict[str, ClientSession] = {}
        self.game_state: Any = None
        self._timer_task: Optional[asyncio.Task[None]] = None
        self._on_state_change = on_state_change

    @property
    def turn_timeout(self) -> int:
        return int(self.config.get("turn_timeout", 0))

    @property
    def is_full(self) -> bool:
        return len(self.sessions) >= self.engine.max_players

    def config_help(self) -> Dict[str, str]:
        return {
            "turn_timeout": "Turn time limit in seconds (0 or 'off' = unlimited, default: 0)",
            **self.engine.config_help(),
        }

    def to_summary(self) -> Dict[str, Any]:
        return {
            "room_id": self.room_id,
            "game": self.engine.name,
            "status": self.status.value,
            "player_count": len(self.sessions),
            "min_players": self.engine.min_players,
            "max_players": self.engine.max_players,
            "config": dict(self.config),
            "config_help": self.config_help(),
            "players": [s.to_summary() for s in self.sessions.values()],
        }

    async def broadcast(
        self,
        event: str,
        data: Dict[str, Any],
        exclude: Optional[ClientSession] = None,
    ) -> None:
        targets = [s for s in self.sessions.values() if s is not exclude]
        if not targets:
            return
        await asyncio.gather(
            *(s.push(event, data) for s in targets),
            return_exceptions=True,
        )

    async def add_player(self, session: ClientSession) -> None:
        assert session.name is not None
        self.sessions[session.name] = session
        session.room_id = self.room_id
        session.ready = False
        session.in_game = False
        await self.broadcast(
            "room.updated",
            {
                "room": self.to_summary(),
                "notice": f"{session.name} joined Room #{self.room_id}.",
            },
            exclude=session,
        )

    async def update_config(
        self,
        session: ClientSession,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        assert session.name is not None
        if not updates:
            raise RuleError("No configuration parameters provided")

        normalized: Dict[str, Any] = {}
        for raw_key, raw_val in updates.items():
            key_low = str(raw_key).strip().lower()
            if key_low in ("turn_timeout", "timeout", "time"):
                val_str = str(raw_val).strip().lower()
                if val_str in ("0", "off", "none", "unlimited"):
                    sec = 0
                else:
                    try:
                        sec = int(val_str)
                    except ValueError as exc:
                        raise RuleError(
                            "'turn_timeout' must be a non-negative integer or 'off'"
                        ) from exc
                    if not (0 <= sec <= 3600):
                        raise RuleError("'turn_timeout' must be between 0 and 3600 seconds")
                normalized["turn_timeout"] = sec
            else:
                norm_k, norm_v = self.engine.parse_config_option(raw_key, raw_val)
                normalized[norm_k] = norm_v

        self.config.update(normalized)
        changes_desc = ", ".join(
            f"{k}={'Unlimited' if k == 'turn_timeout' and v == 0 else v}"
            for k, v in normalized.items()
        )
        await self.broadcast(
            "room.updated",
            {
                "room": self.to_summary(),
                "notice": f"{session.name} updated room settings: {changes_desc}.",
            },
            exclude=session,
        )
        return normalized

    async def remove_player(self, name: str, reason: str = "left") -> None:
        session = self.sessions.pop(name, None)
        if session is None:
            return

        session.room_id = None
        session.ready = False
        was_playing = self.status == RoomStatus.PLAYING
        session.in_game = False

        if was_playing and self.game_state is not None:
            events = self.engine.remove_player(self.game_state, name)
            if self.engine.is_over(self.game_state):
                await self._finish_game(events)
            else:
                await self._broadcast_game_views(events)
                self._arm_turn_timer()
        else:
            await self.broadcast(
                "room.updated",
                {
                    "room": self.to_summary(),
                    "notice": f"{name} {reason} Room #{self.room_id}.",
                },
            )
            await self._check_auto_start()

    async def toggle_ready(self, name: str) -> bool:
        session = self.sessions[name]
        session.ready = not session.ready
        state_word = "READY" if session.ready else "NOT READY"
        await self.broadcast(
            "room.updated",
            {
                "room": self.to_summary(),
                "notice": f"{name} is now {state_word}.",
            },
        )
        await self._check_auto_start()
        return session.ready

    async def _check_auto_start(self) -> None:
        if self.status != RoomStatus.WAITING:
            return
        if len(self.sessions) < self.engine.min_players:
            return
        if all(s.ready for s in self.sessions.values()):
            await self.start_game()

    async def start_game(self, seed: Optional[int] = None) -> None:
        player_ids = list(self.sessions.keys())
        self.game_state = self.engine.setup(
            player_ids,
            seed=seed,
            config=self.config,
        )
        self.status = RoomStatus.PLAYING
        for s in self.sessions.values():
            s.in_game = True

        logger.info(
            "Room #%d started %s with %s (config=%s)",
            self.room_id,
            self.engine.name,
            player_ids,
            self.config,
        )
        await self.broadcast(
            "game.started",
            {
                "room_id": self.room_id,
                "game": self.engine.name,
                "players": player_ids,
                "turn_timeout_sec": self.turn_timeout,
                "config": dict(self.config),
            },
        )
        start_event = DomainEvent(
            type="game_started",
            message=f"{self.engine.name} started! Turn order: {', '.join(self.game_state.player_order)}.",
        )
        await self._broadcast_game_views([start_event])
        self._arm_turn_timer()
        if self._on_state_change:
            self._on_state_change()

    async def apply_player_action(
        self,
        name: str,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        events = self.engine.apply_action(self.game_state, name, action)
        if self.engine.is_over(self.game_state):
            await self._finish_game(events)
        else:
            self._arm_turn_timer()
            await self._broadcast_game_views(events)
        return events

    async def _broadcast_game_views(self, events: List[DomainEvent]) -> None:
        if self.game_state is None:
            return
        serialized_events = [e.to_dict() for e in events]
        tasks = []
        for pid, session in list(self.sessions.items()):
            view = self.engine.get_view(self.game_state, viewer_id=pid)
            tasks.append(
                session.push(
                    "game.state",
                    {
                        "room_id": self.room_id,
                        "game": self.engine.name,
                        "view": view,
                        "events": serialized_events,
                        "turn_timeout_sec": self.turn_timeout,
                    },
                )
            )
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _finish_game(self, events: List[DomainEvent]) -> None:
        self._cancel_turn_timer()
        await self._broadcast_game_views(events)
        result = self.engine.get_result(self.game_state) or {}
        await self.broadcast(
            "game.ended",
            {
                "room_id": self.room_id,
                "game": self.engine.name,
                "result": result,
            },
        )
        logger.info("Room #%d match ended: %s", self.room_id, result.get("summary", ""))

        self.status = RoomStatus.WAITING
        self.game_state = None
        for s in self.sessions.values():
            s.in_game = False
            s.ready = False

        await self.broadcast(
            "room.updated",
            {
                "room": self.to_summary(),
                "notice": "Match finished. Type 'ready' to play again or 'leave' to return to lobby.",
            },
        )
        if self._on_state_change:
            self._on_state_change()

    def _cancel_turn_timer(self) -> None:
        if (
            self._timer_task is not None
            and not self._timer_task.done()
            and self._timer_task is not asyncio.current_task()
        ):
            self._timer_task.cancel()
        self._timer_task = None

    def _arm_turn_timer(self) -> None:
        self._cancel_turn_timer()
        if self.status != RoomStatus.PLAYING or self.game_state is None or self.turn_timeout <= 0:
            return
        actors = self.engine.current_actors(self.game_state)
        if not actors:
            return
        self._timer_task = asyncio.create_task(self._run_turn_timer(actors[0]))

    async def _run_turn_timer(self, actor: str) -> None:
        try:
            if self.turn_timeout > 15:
                await asyncio.sleep(self.turn_timeout - 10)
                if actor in self.sessions:
                    await self.sessions[actor].push(
                        "game.timer_warning",
                        {"seconds_left": 10},
                    )
                await asyncio.sleep(10)
            else:
                await asyncio.sleep(self.turn_timeout)

            if self.status != RoomStatus.PLAYING or self.game_state is None:
                return
            events = self.engine.handle_timeout(self.game_state, actor)
            if self.engine.is_over(self.game_state):
                await self._finish_game(events)
            else:
                await self._broadcast_game_views(events)
                self._arm_turn_timer()
        except asyncio.CancelledError:
            return

    def close(self) -> None:
        self._cancel_turn_timer()
