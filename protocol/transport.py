"""Length-prefixed UTF-8 JSON frame transport over asyncio streams."""

import asyncio
import json
import struct
from typing import Any, Dict, Optional

HEADER_STRUCT = struct.Struct("!I")  # 4-byte unsigned big-endian byte length
MAX_FRAME_BYTES = 1024 * 1024  # 1 MiB safety limit


class ProtocolError(Exception):
    """Raised when an invalid or oversized frame arrives on the wire."""


def encode_frame(payload: Dict[str, Any]) -> bytes:
    """Serialize a dict as UTF-8 JSON prefixed with its 4-byte byte length."""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_FRAME_BYTES:
        raise ProtocolError(f"Frame size {len(body)} exceeds limit {MAX_FRAME_BYTES}")
    return HEADER_STRUCT.pack(len(body)) + body


class JsonStream:
    """Async framed JSON reader/writer over an asyncio TCP connection."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._write_lock = asyncio.Lock()
        self._closed = False

    @property
    def peername(self) -> Any:
        return self._writer.get_extra_info("peername")

    @property
    def is_closed(self) -> bool:
        return self._closed or self._writer.is_closing()

    async def send(self, message: Dict[str, Any]) -> bool:
        """Atomically write and drain a framed JSON message. Returns False if closed."""
        if self.is_closed:
            return False
        frame = encode_frame(message)
        async with self._write_lock:
            if self.is_closed:
                return False
            try:
                self._writer.write(frame)
                await self._writer.drain()
                return True
            except (ConnectionError, OSError, RuntimeError):
                self._closed = True
                return False

    async def recv(self) -> Optional[Dict[str, Any]]:
        """Read exactly one framed JSON message. Returns None on clean EOF / disconnect."""
        try:
            header = await self._reader.readexactly(HEADER_STRUCT.size)
        except asyncio.IncompleteReadError as exc:
            if not exc.partial:
                self._closed = True
                return None
            self._closed = True
            raise ProtocolError("Truncated frame header") from exc
        except (ConnectionError, OSError):
            self._closed = True
            return None

        (length,) = HEADER_STRUCT.unpack(header)
        if length == 0 or length > MAX_FRAME_BYTES:
            self._closed = True
            raise ProtocolError(f"Invalid frame length: {length}")

        try:
            body = await self._reader.readexactly(length)
        except asyncio.IncompleteReadError as exc:
            self._closed = True
            raise ProtocolError("Truncated frame body") from exc
        except (ConnectionError, OSError):
            self._closed = True
            return None

        try:
            obj = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProtocolError(f"Malformed JSON payload: {exc}") from exc

        if not isinstance(obj, dict):
            raise ProtocolError("Top-level JSON payload must be an object")
        return obj

    async def close(self) -> None:
        """Gracefully close the underlying stream."""
        if self._closed:
            return
        self._closed = True
        try:
            self._writer.close()
            await self._writer.wait_closed()
        except (ConnectionError, OSError, RuntimeError):
            pass
