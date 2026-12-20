"""Complete, IO-free Splendor rules engine with sub-phases and view cropping."""

import json
import os
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from engine.base import DomainEvent, GameEngine, RuleError
from engine.registry import GAME_REGISTRY
from .models import (
    COLOR_ALIASES,
    COLOR_CODES,
    COLOR_NAMES,
    Card,
    GOLD_ALIASES,
    MAX_RESERVED,
    MAX_TOKENS,
    NUM_COLORS,
    Noble,
    PlayerState,
    ReservedCard,
    SplendorState,
    TurnPhase,
    WINNING_SCORE,
)

_DATA_PATH = os.path.join(os.path.dirname(__file__), "cards.json")


def _load_card_definitions() -> Tuple[Dict[int, List[Card]], List[Noble]]:
    with open(_DATA_PATH, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    decks: Dict[int, List[Card]] = {}
    for tier_str, items in raw["tiers"].items():
        tier = int(tier_str)
        decks[tier] = [
            Card(
                tier=tier,
                cost=tuple(item["cost"]),  # type: ignore[arg-type]
                bonus=int(item["bonus"]),
                points=int(item["points"]),
            )
            for item in items
        ]

    nobles = [
        Noble(
            id=str(item["id"]),
            cost=tuple(item["cost"]),  # type: ignore[arg-type]
            points=int(item["points"]),
        )
        for item in raw["nobles"]
    ]
    return decks, nobles


def parse_gem_color(token: str, allow_gold: bool = False) -> int:
    """Map user color token to 0..4 (or 5 for gold if allow_gold=True)."""
    key = str(token).strip().lower()
    if key in COLOR_ALIASES:
        return COLOR_ALIASES[key]
    if allow_gold and key in GOLD_ALIASES:
        return NUM_COLORS
    valid = "w/u/g/r/b" + ("/y" if allow_gold else "")
    raise RuleError(f"Unknown gem color '{token}' (expected {valid})")


@GAME_REGISTRY.register
class SplendorEngine(GameEngine):
    """Official Splendor (2-4 players) rules engine."""

    name = "Splendor"
    min_players = 2
    max_players = 4
    turn_timeout_sec = 0  # Unlimited by default

    def default_config(self) -> Dict[str, Any]:
        return {"target_score": WINNING_SCORE}

    def config_help(self) -> Dict[str, str]:
        return {
            "target_score": f"Points required to trigger the final round (5-30, default: {WINNING_SCORE})",
        }

    def parse_config_option(self, key: str, raw_value: Any) -> Tuple[str, Any]:
        norm = key.strip().lower()
        if norm in ("target_score", "score", "points"):
            val = self._parse_int(raw_value, "target_score")
            if not (5 <= val <= 30):
                raise RuleError("'target_score' must be between 5 and 30")
            return "target_score", val
        valid = ", ".join(["turn_timeout", *self.default_config().keys()])
        raise RuleError(f"Unknown setting '{key}' (available: {valid})")

    def setup(
        self,
        player_ids: Sequence[str],
        seed: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> SplendorState:
        num = len(player_ids)
        if not (self.min_players <= num <= self.max_players):
            raise ValueError(
                f"Splendor requires {self.min_players}-{self.max_players} players, got {num}"
            )

        cfg = self.default_config()
        if config:
            cfg.update(config)
        winning_score = int(cfg.get("target_score", WINNING_SCORE))

        rng = random.Random(seed)
        order = list(player_ids)
        rng.shuffle(order)

        decks, all_nobles = _load_card_definitions()
        for tier in (1, 2, 3):
            rng.shuffle(decks[tier])
        rng.shuffle(all_nobles)

        board: Dict[int, List[Card]] = {1: [], 2: [], 3: []}
        for tier in (1, 2, 3):
            for _ in range(4):
                if decks[tier]:
                    board[tier].append(decks[tier].pop())

        nobles = all_nobles[: num + 1]
        gem_per_color = {2: 4, 3: 5, 4: 7}[num]

        return SplendorState(
            player_order=order,
            players={pid: PlayerState(name=pid) for pid in order},
            bank_gems=[gem_per_color] * NUM_COLORS,
            bank_gold=5,
            decks=decks,
            board=board,
            nobles=nobles,
            winning_score=winning_score,
        )

    def current_actors(self, state: SplendorState) -> List[str]:
        actor = state.current_player_id
        return [actor] if actor is not None else []

    def is_over(self, state: SplendorState) -> bool:
        return state.is_over

    def get_result(self, state: SplendorState) -> Optional[Dict[str, Any]]:
        return state.result

    def apply_action(
        self,
        state: SplendorState,
        player_id: str,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        if state.is_over:
            raise RuleError("Game is already over")
        if player_id != state.current_player_id:
            raise RuleError(f"It is {state.current_player_id}'s turn, not {player_id}'s")

        action_type = str(action.get("type", "")).strip().lower()
        player = state.players[player_id]

        if state.phase == TurnPhase.DISCARD_GEMS:
            if action_type != "discard_gems":
                excess = player.total_tokens - MAX_TOKENS
                raise RuleError(
                    f"You must discard {excess} gem(s) first (use: discard <colors...>)"
                )
            return self._do_discard_gems(state, player, action)

        if state.phase == TurnPhase.CHOOSE_NOBLE:
            if action_type != "choose_noble":
                choices = ", ".join(str(i + 1) for i in state.eligible_nobles)
                raise RuleError(
                    f"You must choose a visiting noble first (use: noble <{choices}>)"
                )
            return self._do_choose_noble(state, player, action)

        # TurnPhase.MAIN
        handlers = {
            "take_gems": self._do_take_gems,
            "reserve": self._do_reserve,
            "buy_board": self._do_buy_board,
            "buy_reserved": self._do_buy_reserved,
            "pass": self._do_pass,
        }
        handler = handlers.get(action_type)
        if handler is None:
            raise RuleError(f"Unknown action '{action_type}'")
        return handler(state, player, action)

    def handle_timeout(
        self,
        state: SplendorState,
        player_id: str,
    ) -> List[DomainEvent]:
        if state.is_over or player_id != state.current_player_id:
            return []

        player = state.players[player_id]
        events: List[DomainEvent] = []

        if state.phase == TurnPhase.DISCARD_GEMS:
            discarded: List[str] = []
            while player.total_tokens > MAX_TOKENS:
                # Discard regular gems first, gold last
                picked = False
                for c in range(NUM_COLORS):
                    if player.gems[c] > 0:
                        player.gems[c] -= 1
                        state.bank_gems[c] += 1
                        discarded.append(COLOR_CODES[c])
                        picked = True
                        break
                if not picked and player.gold > 0:
                    player.gold -= 1
                    state.bank_gold += 1
                    discarded.append("Y")
            events.append(
                DomainEvent(
                    type="timeout_discard",
                    message=f"{player.name} timed out; auto-discarded {' '.join(discarded)}.",
                )
            )
            state.phase = TurnPhase.MAIN
            events.extend(self._finish_turn_after_action(state, player))
            return events

        if state.phase == TurnPhase.CHOOSE_NOBLE:
            noble_idx = state.eligible_nobles[0]
            noble = state.nobles.pop(noble_idx)
            player.nobles.append(noble)
            player.score += noble.points
            state.phase = TurnPhase.MAIN
            state.eligible_nobles = []
            events.append(
                DomainEvent(
                    type="timeout_noble",
                    message=f"{player.name} timed out; auto-claimed noble {noble.id} (+{noble.points} pts).",
                )
            )
            events.extend(self._advance_turn(state))
            return events

        events.append(
            DomainEvent(
                type="timeout_pass",
                message=f"{player.name} timed out and passed the turn.",
            )
        )
        events.extend(self._advance_turn(state))
        return events

    def remove_player(
        self,
        state: SplendorState,
        player_id: str,
    ) -> List[DomainEvent]:
        if state.is_over or player_id not in state.players:
            return []

        events: List[DomainEvent] = []
        player = state.players.pop(player_id)
        for c in range(NUM_COLORS):
            state.bank_gems[c] += player.gems[c]
        state.bank_gold += player.gold

        idx = state.player_order.index(player_id)
        was_current = idx == state.current_idx
        was_last_in_round = idx == len(state.player_order) - 1
        state.player_order.pop(idx)

        events.append(
            DomainEvent(
                type="player_left",
                message=f"{player_id} left the game (returned tokens to bank).",
            )
        )

        if len(state.player_order) < self.min_players:
            state.is_over = True
            state.phase = TurnPhase.MAIN
            state.eligible_nobles = []
            winners = list(state.player_order)
            summary = (
                f"Game ended early (not enough players). Winner: {winners[0]}."
                if winners
                else "Game ended with no remaining players."
            )
            state.result = {
                "winners": winners,
                "reason": "forfeit",
                "rankings": self._build_rankings(state),
                "summary": summary,
            }
            events.append(DomainEvent(type="game_over", message=summary))
            return events

        if was_current:
            state.phase = TurnPhase.MAIN
            state.eligible_nobles = []
            if was_last_in_round:
                state.current_idx = 0
                if state.final_round:
                    events.extend(self._finalize_game(state))
                else:
                    state.round_num += 1
            # else state.current_idx now points to the next player naturally
        elif idx < state.current_idx:
            state.current_idx -= 1

        return events

    def get_view(
        self,
        state: SplendorState,
        viewer_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        players_view: List[Dict[str, Any]] = []
        for pid in state.player_order:
            p = state.players[pid]
            reserved_view: List[Dict[str, Any]] = []
            for r in p.reserved:
                can_see = (not r.blind) or (viewer_id == pid) or state.is_over
                if can_see:
                    entry = r.card.to_dict()
                    entry["hidden"] = False
                    entry["blind"] = r.blind
                    reserved_view.append(entry)
                else:
                    reserved_view.append(
                        {
                            "hidden": True,
                            "blind": True,
                            "tier": r.card.tier,
                        }
                    )
            players_view.append(
                {
                    "name": p.name,
                    "score": p.score,
                    "gems": list(p.gems),
                    "gold": p.gold,
                    "total_tokens": p.total_tokens,
                    "bonuses": list(p.bonuses),
                    "purchased_count": p.purchased_count,
                    "nobles_count": len(p.nobles),
                    "reserved": reserved_view,
                }
            )

        current_player = (
            state.players[state.current_player_id]
            if state.current_player_id in state.players
            else None
        )
        excess = (
            max(0, current_player.total_tokens - MAX_TOKENS)
            if state.phase == TurnPhase.DISCARD_GEMS and current_player
            else 0
        )

        return {
            "game": self.name,
            "round": state.round_num,
            "winning_score": state.winning_score,
            "final_round": state.final_round,
            "phase": state.phase.value,
            "current_player": state.current_player_id,
            "excess_gems": excess,
            "eligible_nobles": [i + 1 for i in state.eligible_nobles],
            "bank": {
                "gems": list(state.bank_gems),
                "gold": state.bank_gold,
            },
            "nobles": [n.to_dict() for n in state.nobles],
            "board": {
                str(tier): [c.to_dict() for c in state.board[tier]]
                for tier in (1, 2, 3)
            },
            "deck_counts": {str(tier): len(state.decks[tier]) for tier in (1, 2, 3)},
            "players": players_view,
            "is_over": state.is_over,
            "result": state.result,
        }

    # ------------------------------------------------------------------
    # Action handlers (validate strictly BEFORE mutating state!)
    # ------------------------------------------------------------------

    def _do_take_gems(
        self,
        state: SplendorState,
        player: PlayerState,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        raw_colors = action.get("colors")
        if not isinstance(raw_colors, list) or not raw_colors:
            raise RuleError("Specify gem colors to take (e.g. take r u g, or take r r)")

        colors = [parse_gem_color(c, allow_gold=False) for c in raw_colors]

        if len(colors) == 2 and colors[0] == colors[1]:
            c = colors[0]
            if state.bank_gems[c] < 4:
                raise RuleError(
                    f"Need at least 4 {COLOR_NAMES[c]} gems in bank to take 2 (currently {state.bank_gems[c]})"
                )
            delta = [0] * NUM_COLORS
            delta[c] = 2
        else:
            if len(set(colors)) != len(colors):
                raise RuleError(
                    "Cannot mix duplicate and distinct colors (take 2 identical or up to 3 different)"
                )
            if len(colors) > 3:
                raise RuleError("Cannot take more than 3 different gems")

            available_piles = sum(1 for count in state.bank_gems if count > 0)
            required_distinct = min(3, available_piles)
            if required_distinct == 0:
                raise RuleError("No regular gems remain in the bank")
            if len(colors) != required_distinct:
                raise RuleError(
                    f"Must take {required_distinct} different gem color(s) when {available_piles} pile(s) are available"
                )
            for c in colors:
                if state.bank_gems[c] < 1:
                    raise RuleError(f"No {COLOR_NAMES[c]} gems left in bank")

            delta = [0] * NUM_COLORS
            for c in colors:
                delta[c] += 1

        # Commit mutation
        taken_labels: List[str] = []
        for c in range(NUM_COLORS):
            if delta[c]:
                state.bank_gems[c] -= delta[c]
                player.gems[c] += delta[c]
                taken_labels.extend([COLOR_CODES[c]] * delta[c])

        events = [
            DomainEvent(
                type="take_gems",
                message=f"{player.name} took gems: {' '.join(taken_labels)}.",
            )
        ]
        events.extend(self._check_tokens_or_finish(state, player))
        return events

    def _do_reserve(
        self,
        state: SplendorState,
        player: PlayerState,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        if len(player.reserved) >= MAX_RESERVED:
            raise RuleError(f"You already have {MAX_RESERVED} reserved cards")

        tier = self._parse_int(action.get("tier"), "tier")
        if tier not in (1, 2, 3):
            raise RuleError("Tier must be 1, 2, or 3")

        raw_slot = action.get("slot")
        if raw_slot is None:
            if not state.decks[tier]:
                raise RuleError(f"Tier {tier} deck is empty; cannot blind-reserve")
            card = state.decks[tier].pop()
            player.reserved.append(ReservedCard(card=card, blind=True))
            desc = f"a blind Tier-{tier} card from deck"
        else:
            slot = self._parse_int(raw_slot, "slot")
            row = state.board[tier]
            if not (1 <= slot <= len(row)):
                raise RuleError(f"Slot must be between 1 and {len(row)} for Tier {tier}")
            card = row[slot - 1]
            if state.decks[tier]:
                row[slot - 1] = state.decks[tier].pop()
            else:
                row.pop(slot - 1)
            player.reserved.append(ReservedCard(card=card, blind=False))
            desc = f"Tier-{tier} slot #{slot} ({COLOR_CODES[card.bonus]}, {card.points}pt)"

        got_gold = False
        if state.bank_gold > 0:
            state.bank_gold -= 1
            player.gold += 1
            got_gold = True

        gold_note = " and gained 1 Gold (Y)" if got_gold else " (no Gold left in bank)"
        events = [
            DomainEvent(
                type="reserve",
                message=f"{player.name} reserved {desc}{gold_note}.",
            )
        ]
        events.extend(self._check_tokens_or_finish(state, player))
        return events

    def _do_buy_board(
        self,
        state: SplendorState,
        player: PlayerState,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        tier = self._parse_int(action.get("tier"), "tier")
        if tier not in (1, 2, 3):
            raise RuleError("Tier must be 1, 2, or 3")
        slot = self._parse_int(action.get("slot"), "slot")
        row = state.board[tier]
        if not (1 <= slot <= len(row)):
            raise RuleError(f"Slot must be between 1 and {len(row)} for Tier {tier}")

        card = row[slot - 1]
        paid_gems, paid_gold = self._compute_payment(player, card)

        # Commit payment and purchase
        self._apply_purchase(state, player, card, paid_gems, paid_gold)
        if state.decks[tier]:
            row[slot - 1] = state.decks[tier].pop()
        else:
            row.pop(slot - 1)

        events = [
            DomainEvent(
                type="buy_card",
                message=(
                    f"{player.name} bought Tier-{tier} card "
                    f"(+{COLOR_CODES[card.bonus]} bonus, +{card.points} pt)."
                ),
            )
        ]
        events.extend(self._finish_turn_after_action(state, player))
        return events

    def _do_buy_reserved(
        self,
        state: SplendorState,
        player: PlayerState,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        if not player.reserved:
            raise RuleError("You have no reserved cards to redeem")
        index = self._parse_int(action.get("index", 1), "index")
        if not (1 <= index <= len(player.reserved)):
            raise RuleError(f"Reserved index must be between 1 and {len(player.reserved)}")

        card = player.reserved[index - 1].card
        paid_gems, paid_gold = self._compute_payment(player, card)

        player.reserved.pop(index - 1)
        self._apply_purchase(state, player, card, paid_gems, paid_gold)

        events = [
            DomainEvent(
                type="redeem_card",
                message=(
                    f"{player.name} redeemed reserved Tier-{card.tier} card "
                    f"(+{COLOR_CODES[card.bonus]} bonus, +{card.points} pt)."
                ),
            )
        ]
        events.extend(self._finish_turn_after_action(state, player))
        return events

    def _do_pass(
        self,
        state: SplendorState,
        player: PlayerState,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        events = [
            DomainEvent(
                type="pass",
                message=f"{player.name} passed their turn.",
            )
        ]
        events.extend(self._advance_turn(state))
        return events

    def _do_discard_gems(
        self,
        state: SplendorState,
        player: PlayerState,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        raw_colors = action.get("colors")
        if not isinstance(raw_colors, list) or not raw_colors:
            raise RuleError("Specify gem color(s) to discard")

        parsed = [parse_gem_color(c, allow_gold=True) for c in raw_colors]
        excess = player.total_tokens - MAX_TOKENS
        if len(parsed) > excess:
            raise RuleError(f"You only need to discard {excess} gem(s), got {len(parsed)}")

        need_gems = [0] * NUM_COLORS
        need_gold = 0
        for c in parsed:
            if c == NUM_COLORS:
                need_gold += 1
            else:
                need_gems[c] += 1

        for c in range(NUM_COLORS):
            if need_gems[c] > player.gems[c]:
                raise RuleError(f"You do not have {need_gems[c]} {COLOR_NAMES[c]} gem(s) to discard")
        if need_gold > player.gold:
            raise RuleError(f"You do not have {need_gold} gold gem(s) to discard")

        labels: List[str] = []
        for c in range(NUM_COLORS):
            if need_gems[c]:
                player.gems[c] -= need_gems[c]
                state.bank_gems[c] += need_gems[c]
                labels.extend([COLOR_CODES[c]] * need_gems[c])
        if need_gold:
            player.gold -= need_gold
            state.bank_gold += need_gold
            labels.extend(["Y"] * need_gold)

        events = [
            DomainEvent(
                type="discard_gems",
                message=f"{player.name} discarded: {' '.join(labels)}.",
            )
        ]
        if player.total_tokens <= MAX_TOKENS:
            state.phase = TurnPhase.MAIN
            events.extend(self._finish_turn_after_action(state, player))
        return events

    def _do_choose_noble(
        self,
        state: SplendorState,
        player: PlayerState,
        action: Dict[str, Any],
    ) -> List[DomainEvent]:
        choice_1based = self._parse_int(action.get("index"), "index")
        choice_idx = choice_1based - 1
        if choice_idx not in state.eligible_nobles:
            valid = ", ".join(str(i + 1) for i in state.eligible_nobles)
            raise RuleError(f"Noble #{choice_1based} is not eligible (choose from: {valid})")

        noble = state.nobles.pop(choice_idx)
        player.nobles.append(noble)
        player.score += noble.points
        state.phase = TurnPhase.MAIN
        state.eligible_nobles = []

        events = [
            DomainEvent(
                type="noble_visit",
                message=f"{player.name} was visited by Noble {noble.id} (+{noble.points} pt)!",
            )
        ]
        events.extend(self._advance_turn(state))
        return events

    # ------------------------------------------------------------------
    # Helpers: payment, token cap, noble visits, end-of-round & victory
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_int(value: Any, field_name: str) -> int:
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise RuleError(f"'{field_name}' must be an integer") from exc

    @staticmethod
    def _compute_payment(
        player: PlayerState,
        card: Card,
    ) -> Tuple[List[int], int]:
        paid_gems = [0] * NUM_COLORS
        gold_needed = 0
        for c in range(NUM_COLORS):
            effective = max(0, card.cost[c] - player.bonuses[c])
            use_gem = min(player.gems[c], effective)
            paid_gems[c] = use_gem
            gold_needed += effective - use_gem

        if gold_needed > player.gold:
            missing = gold_needed - player.gold
            raise RuleError(f"Cannot afford card (short by {missing} gem(s) after gold)")
        return paid_gems, gold_needed

    @staticmethod
    def _apply_purchase(
        state: SplendorState,
        player: PlayerState,
        card: Card,
        paid_gems: List[int],
        paid_gold: int,
    ) -> None:
        for c in range(NUM_COLORS):
            player.gems[c] -= paid_gems[c]
            state.bank_gems[c] += paid_gems[c]
        player.gold -= paid_gold
        state.bank_gold += paid_gold
        player.bonuses[card.bonus] += 1
        player.score += card.points
        player.purchased_count += 1

    def _check_tokens_or_finish(
        self,
        state: SplendorState,
        player: PlayerState,
    ) -> List[DomainEvent]:
        if player.total_tokens > MAX_TOKENS:
            excess = player.total_tokens - MAX_TOKENS
            state.phase = TurnPhase.DISCARD_GEMS
            return [
                DomainEvent(
                    type="discard_required",
                    message=f"{player.name} has {player.total_tokens} tokens and must discard {excess}.",
                )
            ]
        return self._finish_turn_after_action(state, player)

    def _finish_turn_after_action(
        self,
        state: SplendorState,
        player: PlayerState,
    ) -> List[DomainEvent]:
        events: List[DomainEvent] = []
        eligible = [
            idx
            for idx, noble in enumerate(state.nobles)
            if all(player.bonuses[c] >= noble.cost[c] for c in range(NUM_COLORS))
        ]
        if len(eligible) == 1:
            noble = state.nobles.pop(eligible[0])
            player.nobles.append(noble)
            player.score += noble.points
            events.append(
                DomainEvent(
                    type="noble_visit",
                    message=f"{player.name} was visited by Noble {noble.id} (+{noble.points} pt)!",
                )
            )
        elif len(eligible) > 1:
            state.phase = TurnPhase.CHOOSE_NOBLE
            state.eligible_nobles = eligible
            choices = ", ".join(str(i + 1) for i in eligible)
            events.append(
                DomainEvent(
                    type="choose_noble_required",
                    message=f"{player.name} qualifies for multiple nobles (#{choices}) and must choose one.",
                )
            )
            return events

        events.extend(self._advance_turn(state))
        return events

    def _advance_turn(self, state: SplendorState) -> List[DomainEvent]:
        events: List[DomainEvent] = []
        was_final = state.final_round
        for pid in state.player_order:
            if state.players[pid].score >= state.winning_score:
                state.final_round = True

        if state.final_round and not was_final:
            events.append(
                DomainEvent(
                    type="final_round",
                    message=(
                        f"A player reached {state.winning_score}+ points! "
                        f"Finishing round {state.round_num} so all players get equal turns."
                    ),
                )
            )

        next_idx = (state.current_idx + 1) % len(state.player_order)
        if next_idx == 0:
            if state.final_round:
                events.extend(self._finalize_game(state))
                return events
            state.round_num += 1
        state.current_idx = next_idx
        return events

    def _finalize_game(self, state: SplendorState) -> List[DomainEvent]:
        state.is_over = True
        rankings = self._build_rankings(state)
        best_key = (rankings[0]["score"], -rankings[0]["purchased_count"])
        winners = [
            r["name"]
            for r in rankings
            if (r["score"], -r["purchased_count"]) == best_key
        ]
        winner_str = ", ".join(winners)
        summary = (
            f"Game Over! Winner: {winner_str} "
            f"({rankings[0]['score']} pts, {rankings[0]['purchased_count']} cards)."
        )
        state.result = {
            "winners": winners,
            "reason": "completed",
            "rankings": rankings,
            "summary": summary,
        }
        return [DomainEvent(type="game_over", message=summary, payload=state.result)]

    @staticmethod
    def _build_rankings(state: SplendorState) -> List[Dict[str, Any]]:
        entries = [
            {
                "name": p.name,
                "score": p.score,
                "purchased_count": p.purchased_count,
                "nobles_count": len(p.nobles),
            }
            for p in state.players.values()
        ]
        entries.sort(key=lambda e: (-e["score"], e["purchased_count"]))
        return entries
