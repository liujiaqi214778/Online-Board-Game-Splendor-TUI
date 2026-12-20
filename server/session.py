"""Per-connection client session representation on the server."""

import time
from typing import Any, Dict, Optional

from protocol import JsonStream, make_error, make_event, make_response


class ClientSession:
    """Represents one connected client inside the server's asyncio loop."""

    def __init__(self, stream: JsonStream) -> None:
        self.stream = stream
        self.name: Optional[str] = None
        self.room_id: Optional[int] = None
        self.ready: bool = False
        self.in_game: bool = False
        self.connected_at: float = time.monotonic()

    @property
    def status_label(self) -> str:
        if self.in_game:
            return "PLAYING"
        if self.room_id is not None:
            return "READY" if self.ready else "IN_ROOM"
        return "LOBBY"

    def to_summary(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status_label,
            "room_id": self.room_id,
            "ready": self.ready,
        }

    async def reply(self, req_id: str, data: Optional[Dict[str, Any]] = None) -> bool:
        return await self.stream.send(make_response(req_id, data))

    async def reply_error(self, req_id: str, code: str, message: str) -> bool:
        return await self.stream.send(make_error(req_id, code, message))

    async def push(self, event: str, data: Optional[Dict[str, Any]] = None) -> bool:
        return await self.stream.send(make_event(event, data))

    async def close(self, reason: Optional[str] = None) -> None:
        if reason and not self.stream.is_closed:
            await self.push("server.closed", {"reason": reason})
        await self.stream.close()
