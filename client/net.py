"""Async client network transport correlating request/response and push events."""

import asyncio
import socket
from typing import Any, Awaitable, Callable, Dict, Optional

from protocol import (
    JsonStream,
    KIND_EVT,
    KIND_RES,
    PROTOCOL_VERSION,
    ProtocolError,
    make_request,
)

EventCallback = Callable[[str, Dict[str, Any]], Awaitable[None]]


class ServerError(Exception):
    """Raised when the server replies with ok=False."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


class NetworkClient:
    """Multiplexes RPC-style requests and asynchronous server events over one JsonStream."""

    def __init__(self, on_event: Optional[EventCallback] = None) -> None:
        self._stream: Optional[JsonStream] = None
        self._reader_task: Optional[asyncio.Task[None]] = None
        self._pending: Dict[str, asyncio.Future[Dict[str, Any]]] = {}
        self._on_event = on_event
        self.event_queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
        self.username: Optional[str] = None

    @property
    def is_connected(self) -> bool:
        return self._stream is not None and not self._stream.is_closed

    async def connect(self, host: str, port: int) -> None:
        reader, writer = await asyncio.open_connection(host, port)
        self._stream = JsonStream(reader, writer)
        self._reader_task = asyncio.create_task(self._read_loop())

    async def connect_sock(self, sock: socket.socket) -> None:
        reader, writer = await asyncio.open_connection(sock=sock)
        self._stream = JsonStream(reader, writer)
        self._reader_task = asyncio.create_task(self._read_loop())

    async def login(self, name: str) -> Dict[str, Any]:
        data = await self.request(
            "auth.login",
            {"version": PROTOCOL_VERSION, "name": name},
        )
        self.username = str(data["name"])
        return data

    async def request(
        self,
        action: str,
        data: Optional[Dict[str, Any]] = None,
        timeout: float = 10.0,
    ) -> Dict[str, Any]:
        if not self.is_connected or self._stream is None:
            raise ConnectionError("Not connected to server")

        req = make_request(action, data)
        req_id = req["id"]
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut

        try:
            sent = await self._stream.send(req)
            if not sent:
                raise ConnectionError("Connection closed while sending request")
            res = await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(req_id, None)

        if not res.get("ok", False):
            err = res.get("error") or {}
            raise ServerError(
                str(err.get("code", "ERROR")),
                str(err.get("message", "Request failed")),
            )
        return dict(res.get("data") or {})

    async def close(self) -> None:
        if self._stream is not None and not self._stream.is_closed:
            await self._stream.send(make_request("auth.logout"))
            await self._stream.close()
        if self._reader_task is not None and not self._reader_task.done():
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
        self._fail_pending(ConnectionError("Client closed connection"))

    async def _read_loop(self) -> None:
        assert self._stream is not None
        disconnect_reason = "Disconnected from server"
        try:
            while not self._stream.is_closed:
                msg = await self._stream.recv()
                if msg is None:
                    break
                kind = msg.get("kind")
                if kind == KIND_RES:
                    req_id = str(msg.get("id", ""))
                    fut = self._pending.get(req_id)
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
                elif kind == KIND_EVT:
                    event_name = str(msg.get("event", ""))
                    payload = dict(msg.get("data") or {})
                    if event_name == "server.closed" and payload.get("reason"):
                        disconnect_reason = str(payload["reason"])
                    await self._dispatch_event(event_name, payload)
        except ProtocolError as exc:
            disconnect_reason = f"Protocol error: {exc}"
        except asyncio.CancelledError:
            return
        finally:
            self._fail_pending(ConnectionError(disconnect_reason))
            await self._dispatch_event("connection.lost", {"reason": disconnect_reason})

    async def _dispatch_event(self, event: str, data: Dict[str, Any]) -> None:
        await self.event_queue.put({"event": event, "data": data})
        if self._on_event is not None:
            await self._on_event(event, data)

    def _fail_pending(self, exc: BaseException) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(exc)
        self._pending.clear()
