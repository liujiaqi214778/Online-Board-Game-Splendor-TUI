"""Unit tests for the Splendor rules engine and ANSI renderer."""

import unittest

from client.renderers.base import visible_len
from client.renderers.splendor import SplendorRenderer
from engine import RuleError
from engine.splendor import Card, Noble, SplendorEngine, TurnPhase


class SplendorEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = SplendorEngine()

    def test_setup_gem_and_noble_counts_by_player_count(self) -> None:
        s2 = self.engine.setup(["a", "b"], seed=1)
        self.assertEqual(s2.bank_gems, [4, 4, 4, 4, 4])
        self.assertEqual(s2.bank_gold, 5)
        self.assertEqual(len(s2.nobles), 3)

        s3 = self.engine.setup(["a", "b", "c"], seed=1)
        self.assertEqual(s3.bank_gems, [5, 5, 5, 5, 5])
        self.assertEqual(len(s3.nobles), 4)

        s4 = self.engine.setup(["a", "b", "c", "d"], seed=1)
        self.assertEqual(s4.bank_gems, [7, 7, 7, 7, 7])
        self.assertEqual(len(s4.nobles), 5)

    def test_take_gems_and_discard_subphase(self) -> None:
        state = self.engine.setup(["alice", "bob"], seed=42)
        actor = state.current_player_id
        assert actor is not None
        p = state.players[actor]
        p.gems = [3, 3, 2, 1, 0]  # 9 tokens already

        # Take 3 distinct gems -> 12 tokens -> enters DISCARD_GEMS
        self.engine.apply_action(state, actor, {"type": "take_gems", "colors": ["w", "u", "g"]})
        self.assertEqual(state.phase, TurnPhase.DISCARD_GEMS)
        self.assertEqual(state.current_player_id, actor)
        self.assertEqual(p.total_tokens, 12)

        # Taking normal action while in DISCARD_GEMS is rejected without mutating state
        with self.assertRaises(RuleError):
            self.engine.apply_action(state, actor, {"type": "pass"})

        # Discard 2 gems -> drops to 10 -> advances turn to other player
        self.engine.apply_action(state, actor, {"type": "discard_gems", "colors": ["w", "u"]})
        self.assertEqual(state.phase, TurnPhase.MAIN)
        self.assertEqual(p.total_tokens, 10)
        self.assertNotEqual(state.current_player_id, actor)

    def test_take_two_same_requires_four_in_bank(self) -> None:
        state = self.engine.setup(["alice", "bob"], seed=7)
        actor = state.current_player_id
        assert actor is not None
        state.bank_gems[0] = 3
        with self.assertRaises(RuleError):
            self.engine.apply_action(state, actor, {"type": "take_gems", "colors": ["w", "w"]})
        self.assertEqual(state.bank_gems[0], 3)

    def test_buy_card_applies_permanent_bonuses_and_gold_correctly(self) -> None:
        state = self.engine.setup(["alice", "bob"], seed=10)
        actor = state.current_player_id
        assert actor is not None
        p = state.players[actor]

        # Force a known card on Tier 1 Slot 1: cost 3W, 2U, 0G, 0R, 0B -> +1 pt, Red bonus
        state.board[1][0] = Card(tier=1, cost=(3, 2, 0, 0, 0), bonus=3, points=1)
        p.bonuses = [2, 0, 0, 0, 0]  # 2 White bonuses -> needs only 1W + 2U
        p.gems = [1, 1, 0, 0, 0]     # Has 1W + 1U (short 1U)
        p.gold = 1                   # Has 1 Gold to cover 1U shortfall
        bank_before = list(state.bank_gems)
        gold_before = state.bank_gold

        self.engine.apply_action(state, actor, {"type": "buy_board", "tier": 1, "slot": 1})

        self.assertEqual(p.gems, [0, 0, 0, 0, 0])
        self.assertEqual(p.gold, 0)
        self.assertEqual(p.bonuses[3], 1)
        self.assertEqual(p.score, 1)
        # Only 1W, 1U, and 1 Gold should return to bank (NOT 3W!)
        self.assertEqual(state.bank_gems[0], bank_before[0] + 1)
        self.assertEqual(state.bank_gems[1], bank_before[1] + 1)
        self.assertEqual(state.bank_gold, gold_before + 1)

    def test_blind_reserve_masks_card_for_opponents(self) -> None:
        state = self.engine.setup(["alice", "bob"], seed=99)
        first = state.current_player_id
        assert first is not None
        other = "bob" if first == "alice" else "alice"

        self.engine.apply_action(state, first, {"type": "reserve", "tier": 2, "slot": None})

        owner_view = self.engine.get_view(state, viewer_id=first)
        other_view = self.engine.get_view(state, viewer_id=other)

        owner_res = next(p for p in owner_view["players"] if p["name"] == first)["reserved"][0]
        other_res = next(p for p in other_view["players"] if p["name"] == first)["reserved"][0]

        self.assertFalse(owner_res["hidden"])
        self.assertIn("cost", owner_res)
        self.assertTrue(other_res["hidden"])
        self.assertNotIn("cost", other_res)

    def test_multiple_nobles_choice_and_equal_turns_tiebreaker(self) -> None:
        state = self.engine.setup(["alice", "bob"], seed=5)
        p1_id, p2_id = state.player_order[0], state.player_order[1]
        p1, p2 = state.players[p1_id], state.players[p2_id]

        # Set 2 nobles that p1 will simultaneously qualify for after buying a card
        state.nobles = [
            Noble(id="N_A", cost=(3, 3, 0, 0, 0), points=3),
            Noble(id="N_B", cost=(3, 0, 3, 0, 0), points=3),
        ]
        p1.bonuses = [2, 3, 3, 0, 0]
        p1.score = 11
        p1.purchased_count = 5
        state.board[1][0] = Card(tier=1, cost=(0, 0, 0, 0, 0), bonus=0, points=1)

        # p1 buys card -> reaches 12pt + qualifies for both nobles -> CHOOSE_NOBLE phase
        self.engine.apply_action(state, p1_id, {"type": "buy_board", "tier": 1, "slot": 1})
        self.assertEqual(state.phase, TurnPhase.CHOOSE_NOBLE)
        self.assertEqual(state.current_player_id, p1_id)

        # p1 picks noble #2 -> reaches 15pt -> triggers final_round, now p2 still gets equal turn!
        self.engine.apply_action(state, p1_id, {"type": "choose_noble", "index": 2})
        self.assertTrue(state.final_round)
        self.assertFalse(state.is_over)
        self.assertEqual(state.current_player_id, p2_id)

        # Give p2 15 pts with FEWER purchased cards (4 vs p1's 6) -> p2 wins tiebreaker!
        p2.score = 15
        p2.purchased_count = 4
        self.engine.apply_action(state, p2_id, {"type": "pass"})

        self.assertTrue(state.is_over)
        result = self.engine.get_result(state)
        assert result is not None
        self.assertEqual(result["winners"], [p2_id])

    def test_renderer_alignment_and_command_parser(self) -> None:
        state = self.engine.setup(["alice", "bob", "carol", "dave"], seed=12)
        first = state.current_player_id
        assert first is not None
        self.engine.apply_action(state, first, {"type": "reserve", "tier": 1, "slot": None})
        second = state.current_player_id
        assert second is not None
        self.engine.apply_action(state, second, {"type": "reserve", "tier": 2, "slot": 1})

        renderer = SplendorRenderer()
        view = self.engine.get_view(state, viewer_id="alice")
        board_str = renderer.render_board(view, viewer_name="alice")
        for line in board_str.splitlines():
            self.assertEqual(visible_len(line), renderer.WIDTH, f"Misaligned line: {line!r}")

        self.assertEqual(
            renderer.parse_command(["take", "r", "u", "g"]),
            {"type": "take_gems", "colors": ["r", "u", "g"]},
        )
        self.assertEqual(
            renderer.parse_command(["buy", "2", "3"]),
            {"type": "buy_board", "tier": 2, "slot": 3},
        )
        self.assertEqual(
            renderer.parse_command(["u", "1"]),
            {"type": "reserve", "tier": 1, "slot": None},
        )


if __name__ == "__main__":
    unittest.main()
