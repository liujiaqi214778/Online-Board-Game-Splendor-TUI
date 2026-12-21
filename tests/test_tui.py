"""Headless Textual Pilot end-to-end tests for BoardGameTUIApp and SplendorTUIView."""

import asyncio
import socket
import unittest

from textual.widgets import Button, ContentSwitcher, Input

from client.net import NetworkClient
from client.tui import BoardGameTUIApp
from server import GameServer, LobbyManager


class TextualTUITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.lobby = LobbyManager(default_rooms=2)
        self.server = GameServer(host="127.0.0.1", port=0, lobby=self.lobby)
        self._server_tasks = []
        self._extra_clients = []

    async def asyncTearDown(self) -> None:
        for c in self._extra_clients:
            await c.close()
        await self.server.lobby.shutdown()
        for t in self._server_tasks:
            if not t.done():
                t.cancel()

    async def _make_pair(self) -> socket.socket:
        server_sock, client_sock = socket.socketpair()
        server_sock.setblocking(False)
        client_sock.setblocking(False)
        task = await self.server.attach_socket(server_sock)
        self._server_tasks.append(task)
        return client_sock

    async def _connect_peer(self, name: str) -> NetworkClient:
        sock = await self._make_pair()
        peer = NetworkClient()
        await peer.connect_sock(sock)
        await peer.login(name)
        self._extra_clients.append(peer)
        return peer

    async def test_tui_lobby_room_config_and_splendor_interactive_play(self) -> None:
        alice_sock = await self._make_pair()
        bob = await self._connect_peer("bob")

        app = BoardGameTUIApp(
            host="127.0.0.1",
            port=26104,
            username="alice",
            sock=alice_sock,
        )

        async with app.run_test(size=(140, 48)) as pilot:
            await pilot.pause(0.1)
            switcher = app.query_one("#stage-switcher", ContentSwitcher)
            self.assertEqual(switcher.current, "pane-lobby")

            # 1. Alice joins selected Room #0 via button press
            app.query_one("#btn-join-selected", Button).press()
            await pilot.pause(0.1)
            self.assertEqual(switcher.current, "pane-room")

            # 2. Alice updates target_score to 12 in room config bar
            score_inp = app.query_one("#inp-target-score", Input)
            score_inp.value = "12"
            app.query_one("#btn-apply-config", Button).press()
            await pilot.pause(0.1)
            self.assertEqual(self.lobby.rooms[0].config["target_score"], 12)

            # 3. Bob joins Room #0 and readies; Alice presses Ready button -> Game starts!
            await bob.request("room.join", {"room_id": 0})
            await bob.request("room.ready")
            app.query_one("#btn-ready", Button).press()
            await pilot.pause(0.15)

            self.assertEqual(switcher.current, "pane-game")
            self.assertIsNotNone(app.game_widget)

            # Ensure it is Alice's turn (if Bob went first, Bob passes)
            room = self.lobby.rooms[0]
            if room.game_state.current_player_id == "bob":
                await bob.request("game.action", {"action": {"type": "pass"}})
                await pilot.pause(0.1)

            self.assertEqual(room.game_state.current_player_id, "alice")

            # 4. Alice stages 3 gems (W, U, G) by pressing gem buttons and confirms Take
            app.query_one("#btn-gem-0", Button).press()
            app.query_one("#btn-gem-1", Button).press()
            app.query_one("#btn-gem-2", Button).press()
            await pilot.pause()
            app.query_one("#btn-take-confirm", Button).press()
            await pilot.pause(0.1)

            self.assertEqual(room.game_state.players["alice"].gems[:3], [1, 1, 1])
            self.assertEqual(room.game_state.current_player_id, "bob")

            # 5. Bob passes back; Alice blind-reserves Tier 1 card via button
            await bob.request("game.action", {"action": {"type": "pass"}})
            await pilot.pause(0.1)
            app.query_one("#btn-blind-1", Button).press()
            await pilot.pause(0.1)

            self.assertEqual(len(room.game_state.players["alice"].reserved), 1)
            self.assertEqual(room.game_state.players["alice"].gold, 1)

            # 6. Alice leaves/forfeits match via Leave button -> returns to lobby
            app.query_one("#btn-leave-game", Button).press()
            await pilot.pause(0.1)
            self.assertEqual(switcher.current, "pane-lobby")

    async def test_tui_buy_discard_subphase_and_chat(self) -> None:
        alice_sock = await self._make_pair()
        bob = await self._connect_peer("bob")
        app = BoardGameTUIApp("127.0.0.1", 26104, "alice", sock=alice_sock)

        async with app.run_test(size=(140, 48)) as pilot:
            await pilot.pause(0.1)
            app.query_one("#btn-join-selected", Button).press()
            await pilot.pause(0.1)
            await bob.request("room.join", {"room_id": 0})
            await bob.request("room.ready")
            app.query_one("#btn-ready", Button).press()
            await pilot.pause(0.15)

            room = self.lobby.rooms[0]
            if room.game_state.current_player_id == "bob":
                await bob.request("game.action", {"action": {"type": "pass"}})
                await pilot.pause(0.1)

            # Give Alice 9 gems so taking 3 triggers DISCARD_GEMS sub-phase bar
            room.game_state.players["alice"].gems = [2, 2, 2, 2, 1]
            app.query_one("#btn-gem-0", Button).press()
            app.query_one("#btn-gem-1", Button).press()
            app.query_one("#btn-gem-2", Button).press()
            await pilot.pause()
            app.query_one("#btn-take-confirm", Button).press()
            await pilot.pause(0.1)

            self.assertEqual(room.game_state.phase.value, "DISCARD_GEMS")
            # Discard 2 excess gems via TUI sub-phase buttons
            app.query_one("#btn-discard-0", Button).press()
            await pilot.pause(0.1)
            app.query_one("#btn-discard-1", Button).press()
            await pilot.pause(0.1)
            self.assertEqual(room.game_state.phase.value, "MAIN")
            self.assertEqual(room.game_state.current_player_id, "bob")

            # Send room chat from TUI input box
            chat_inp = app.query_one("#chat-input", Input)
            chat_inp.value = "hello from tui"
            await chat_inp.action_submit()
            await pilot.pause(0.1)
            evt = await asyncio.wait_for(bob.event_queue.get(), timeout=2.0)
            while evt["event"] != "chat.message":
                evt = await asyncio.wait_for(bob.event_queue.get(), timeout=2.0)
            self.assertEqual(evt["data"]["message"], "hello from tui")


if __name__ == "__main__":
    unittest.main()
