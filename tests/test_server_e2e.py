"""End-to-end async integration tests for GameServer and NetworkClient."""

import asyncio
import io
import socket
import unittest
from unittest.mock import patch

from client.cli import BoardGameCLI
from client.net import NetworkClient, ServerError
from server import GameServer, LobbyManager


class ServerEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        # Default LobbyManager: verify default turn_timeout is 0 (unlimited)
        self.lobby = LobbyManager(default_rooms=2)
        self.server = GameServer(host="127.0.0.1", port=0, lobby=self.lobby)
        self.clients = []
        self._server_tasks = []

    async def asyncTearDown(self) -> None:
        for c in self.clients:
            await c.close()
        await self.server.lobby.shutdown()
        for t in self._server_tasks:
            if not t.done():
                t.cancel()

    async def _open_client(self) -> NetworkClient:
        server_sock, client_sock = socket.socketpair()
        server_sock.setblocking(False)
        client_sock.setblocking(False)
        task = await self.server.attach_socket(server_sock)
        self._server_tasks.append(task)
        client = NetworkClient()
        await client.connect_sock(client_sock)
        self.clients.append(client)
        return client

    async def _connect_user(self, name: str) -> NetworkClient:
        client = await self._open_client()
        await client.login(name)
        return client

    @staticmethod
    async def _wait_for_event(client: NetworkClient, target_event: str, timeout: float = 3.0):
        async def _consume():
            while True:
                item = await client.event_queue.get()
                if item["event"] == target_event:
                    return item["data"]

        return await asyncio.wait_for(_consume(), timeout=timeout)

    async def test_full_room_flow_blind_view_cropping_and_forfeit(self) -> None:
        alice = await self._connect_user("alice")
        bob = await self._connect_user("bob")

        # Duplicate login rejected
        dup = await self._open_client()
        with self.assertRaises(ServerError):
            await dup.login("alice")

        # Both join Room #0 and ready up -> match auto-starts
        await alice.request("room.join", {"room_id": 0})
        await bob.request("room.join", {"room_id": 0})
        await alice.request("room.ready")
        await bob.request("room.ready")

        alice_init = await self._wait_for_event(alice, "game.state")
        bob_init = await self._wait_for_event(bob, "game.state")

        first_turn = alice_init["view"]["current_player"]
        self.assertEqual(first_turn, bob_init["view"]["current_player"])

        active_client = alice if first_turn == "alice" else bob
        passive_client = bob if first_turn == "alice" else alice

        # Active player blind-reserves a Tier-1 card
        await active_client.request(
            "game.action",
            {"action": {"type": "reserve", "tier": 1, "slot": None}},
        )

        active_state = await self._wait_for_event(active_client, "game.state")
        passive_state = await self._wait_for_event(passive_client, "game.state")

        active_res = next(
            p for p in active_state["view"]["players"] if p["name"] == first_turn
        )["reserved"][0]
        passive_res = next(
            p for p in passive_state["view"]["players"] if p["name"] == first_turn
        )["reserved"][0]

        self.assertFalse(active_res["hidden"])
        self.assertTrue(passive_res["hidden"])

        # Whisper chat works
        await alice.request("chat.send", {"to": "bob", "message": "gl hf"})
        chat_evt = await self._wait_for_event(bob, "chat.message")
        self.assertEqual(chat_evt["message"], "gl hf")
        self.assertEqual(chat_evt["scope"], "whisper")

        # Active player leaves mid-game -> game ends by forfeit, room returns to WAITING
        await active_client.request("room.leave")
        ended = await self._wait_for_event(passive_client, "game.ended")
        self.assertEqual(ended["result"]["reason"], "forfeit")
        self.assertEqual(self.lobby.rooms[0].status.value, "WAITING")

    async def test_turn_timeout_and_admin_commands(self) -> None:
        # Verify default room config has unlimited timeout (0) and target_score 15
        self.assertEqual(self.lobby.rooms[1].config["turn_timeout"], 0)
        self.assertEqual(self.lobby.rooms[1].config["target_score"], 15)

        alice = await self._connect_user("alice")
        bob = await self._connect_user("bob")

        # Joining does NOT push a duplicate room.updated event to the joiner
        await alice.request("room.join", {"room_id": 1})
        self.assertTrue(alice.event_queue.empty())

        # When bob joins, alice gets room.updated once, bob's event queue stays empty
        await bob.request("room.join", {"room_id": 1})
        self.assertTrue(bob.event_queue.empty())
        join_evt = await self._wait_for_event(alice, "room.updated")
        self.assertIn("bob joined", join_evt["notice"])

        # Pre-game parameter setup: set turn_timeout=1s and target_score=12
        cfg_res = await alice.request(
            "room.config",
            {"settings": {"timeout": "1", "score": "12"}},
        )
        self.assertEqual(cfg_res["room"]["config"]["turn_timeout"], 1)
        self.assertEqual(cfg_res["room"]["config"]["target_score"], 12)
        bob_cfg_evt = await self._wait_for_event(bob, "room.updated")
        self.assertEqual(bob_cfg_evt["room"]["config"]["target_score"], 12)

        await alice.request("room.ready")
        await bob.request("room.ready")

        init_state = await self._wait_for_event(alice, "game.state")
        self.assertEqual(init_state["view"]["winning_score"], 12)
        first_actor = init_state["view"]["current_player"]

        # Changing settings mid-game is rejected
        with self.assertRaises(ServerError):
            await alice.request("room.config", {"settings": {"timeout": "off"}})

        # Wait for 1-second turn timer configured via room.config to auto-pass turn
        next_state = await self._wait_for_event(alice, "game.state", timeout=3.0)
        self.assertNotEqual(next_state["view"]["current_player"], first_actor)

        # Admin report and lock/unlock commands
        report = await self.server.execute_admin_command("report")
        self.assertIn("alice", report)
        await self.server.execute_admin_command("lock")
        self.assertTrue(self.lobby.locked)
        await self.server.execute_admin_command("unlock")
        self.assertFalse(self.lobby.locked)

    async def test_cli_cd_set_quit_and_single_join_output(self) -> None:
        server_sock, client_sock = socket.socketpair()
        server_sock.setblocking(False)
        client_sock.setblocking(False)
        task = await self.server.attach_socket(server_sock)
        self._server_tasks.append(task)

        cli = BoardGameCLI("127.0.0.1", 0, "carol")
        await cli.net.connect_sock(client_sock)
        self.clients.append(cli.net)
        await cli.net.login("carol")

        buf = io.StringIO()
        with patch("sys.stdout", buf):
            await cli._dispatch_line("cd 0")
            # Let event loop flush any pending tasks to confirm no second push output arrives
            await asyncio.sleep(0.05)

        join_output = buf.getvalue()
        self.assertEqual(join_output.count("Room #0 [Splendor]"), 1)
        self.assertIn("turn_timeout=Unlimited", join_output)

        buf2 = io.StringIO()
        with patch("sys.stdout", buf2):
            await cli._dispatch_line("set timeout 45")
            await cli._dispatch_line("quit")

        self.assertIn("turn_timeout=45s", buf2.getvalue())
        self.assertIsNone(cli.current_room)
        self.assertIn("Left Room #0", buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
