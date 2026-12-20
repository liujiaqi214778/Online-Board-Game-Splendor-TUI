"""Unit tests for length-prefixed UTF-8 JSON framing and stream transport."""

import asyncio
import unittest

from protocol import (
    JsonStream,
    KIND_EVT,
    KIND_REQ,
    KIND_RES,
    ProtocolError,
    encode_frame,
    make_error,
    make_event,
    make_request,
    make_response,
)


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_multibyte_utf8_and_fragmented_tcp_stream(self) -> None:
        """Verify Chinese/ANSI payloads survive 1-byte-at-a-time TCP fragmentation."""
        messages = [
            make_request("chat.send", {"message": "你好，璀璨宝石！\033[32mREADY\033[0m"}, req_id="r1"),
            make_response("r1", {"delivered": True}),
            make_error("r2", "RULE_VIOLATION", "筹码不足"),
            make_event("room.updated", {"notice": "玩家一 加入了房间"}),
        ]

        reader = asyncio.StreamReader()
        raw_stream = b"".join(encode_frame(m) for m in messages)

        # Feed 3 bytes at a time to simulate extreme TCP fragmentation & sticky packets
        for idx in range(0, len(raw_stream), 3):
            reader.feed_data(raw_stream[idx : idx + 3])
        reader.feed_eof()

        # Dummy writer object only used for reading test
        class _DummyWriter:
            def is_closing(self) -> bool:
                return False

            def get_extra_info(self, name: str):
                return ("127.0.0.1", 12345)

        stream = JsonStream(reader, _DummyWriter())  # type: ignore[arg-type]
        received = []
        while True:
            item = await stream.recv()
            if item is None:
                break
            received.append(item)

        self.assertEqual(received, messages)
        self.assertEqual(received[0]["kind"], KIND_REQ)
        self.assertEqual(received[1]["kind"], KIND_RES)
        self.assertEqual(received[3]["kind"], KIND_EVT)

    async def test_truncated_frame_raises_protocol_error(self) -> None:
        reader = asyncio.StreamReader()
        frame = encode_frame(make_request("ping"))
        reader.feed_data(frame[:6])  # Incomplete body
        reader.feed_eof()

        class _DummyWriter:
            def is_closing(self) -> bool:
                return False

        stream = JsonStream(reader, _DummyWriter())  # type: ignore[arg-type]
        with self.assertRaises(ProtocolError):
            await stream.recv()


if __name__ == "__main__":
    unittest.main()
