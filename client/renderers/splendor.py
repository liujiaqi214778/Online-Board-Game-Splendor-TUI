"""ANSI terminal renderer and CLI command translator for Splendor."""

from typing import Any, Dict, List, Optional, Sequence

from .base import (
    CommandParseError,
    GameRenderer,
    RENDERER_REGISTRY,
    box_divider,
    box_line,
    pad_right,
)

# Color order: 0=White, 1=Blue, 2=Green, 3=Red, 4=Black, 5=Gold(Yellow)
_BADGES = (
    "\033[1;30;47m W \033[0m",
    "\033[1;37;44m U \033[0m",
    "\033[1;30;42m G \033[0m",
    "\033[1;37;41m R \033[0m",
    "\033[1;37;100m B \033[0m",
    "\033[1;30;43m Y \033[0m",
)

_TEXT_TAGS = (
    "\033[1;37mW\033[0m",
    "\033[1;34mU\033[0m",
    "\033[1;32mG\033[0m",
    "\033[1;31mR\033[0m",
    "\033[1;90mB\033[0m",
    "\033[1;33mY\033[0m",
)

_TIER_LABELS = {
    3: "\033[35;1mTier 3 (***)\033[0m",
    2: "\033[33;1mTier 2 ( **)\033[0m",
    1: "\033[32;1mTier 1 (  *)\033[0m",
}


def _format_costs(cost: Sequence[int]) -> str:
    parts = [f"{amt}{_TEXT_TAGS[idx]}" for idx, amt in enumerate(cost) if amt > 0]
    return " ".join(parts) if parts else "0"


@RENDERER_REGISTRY.register
class SplendorRenderer(GameRenderer):
    """Renders Splendor game views and parses Splendor CLI commands."""

    game_name = "Splendor"
    WIDTH = 92

    def render_board(self, view: Dict[str, Any], viewer_name: str) -> str:
        w = self.WIDTH
        round_no = view.get("round", 1)
        goal = view.get("winning_score", 15)
        final_flag = " \033[31;1m[FINAL ROUND]\033[0m" if view.get("final_round") else ""
        current = view.get("current_player") or "-"
        phase = view.get("phase", "MAIN")
        turn_banner = (
            "\033[32;1mYOUR TURN\033[0m"
            if current == viewer_name and not view.get("is_over")
            else f"Turn: {current}"
        )

        lines: List[str] = [
            box_divider(w, "="),
            box_line(
                f"\033[1mSPLENDOR\033[0m | Round {round_no}{final_flag} | "
                f"Goal: {goal}pt | Phase: {phase} | {turn_banner}",
                w,
            ),
            box_divider(w, "-"),
        ]

        # Nobles section (wrap at 3 per row so 4-player 5-noble boards never overflow)
        nobles = view.get("nobles") or []
        if not nobles:
            lines.append(box_line("Nobles: (none remaining)", w))
        else:
            noble_cells = [
                pad_right(f"#{idx} [{n['points']}pt: {_format_costs(n['cost'])}]", 24)
                for idx, n in enumerate(nobles, 1)
            ]
            for start in range(0, len(noble_cells), 3):
                prefix = "Nobles:  " if start == 0 else "         "
                lines.append(box_line(prefix + " ".join(noble_cells[start : start + 3]), w))

        # Bank section
        bank = view.get("bank") or {"gems": [0] * 5, "gold": 0}
        gems = list(bank.get("gems", [0] * 5)) + [int(bank.get("gold", 0))]
        bank_parts = [f"{_BADGES[i]} x{gems[i]}" for i in range(6)]
        lines.append(box_divider(w, "-"))
        lines.append(box_line("Bank:    " + "   ".join(bank_parts), w))
        lines.append(box_divider(w, "-"))

        # Development card tiers (3 -> 1)
        board = view.get("board") or {}
        deck_counts = view.get("deck_counts") or {}
        col_w = 17
        for tier in (3, 2, 1):
            cards = board.get(str(tier)) or []
            rem = deck_counts.get(str(tier), 0)
            left_hdr = pad_right(f"{_TIER_LABELS[tier]}", 14)
            left_rem = pad_right(f"Deck: {rem:>2} left", 14)

            top_cells = []
            bot_cells = []
            for slot_idx in range(4):
                if slot_idx < len(cards):
                    c = cards[slot_idx]
                    hdr = f"#{slot_idx + 1} {_BADGES[c['bonus']]} {c['points']}pt"
                    cst = _format_costs(c["cost"])
                else:
                    hdr = f"#{slot_idx + 1} (empty)"
                    cst = "-"
                top_cells.append(pad_right(hdr, col_w))
                bot_cells.append(pad_right("  " + cst, col_w))

            lines.append(box_line(left_hdr + " " + " ".join(top_cells), w))
            lines.append(box_line(left_rem + " " + " ".join(bot_cells), w))
            lines.append(box_divider(w, "-"))

        # Players section
        hdr_cols = "  ".join(pad_right(_BADGES[i], 6) for i in range(6))
        lines.append(
            box_line(
                pad_right("Player (gem+card)", 19) + hdr_cols + "  Tokens  Score",
                w,
            )
        )
        for p in view.get("players") or []:
            is_curr = p["name"] == current and not view.get("is_over")
            marker = "\033[32;1m>\033[0m" if is_curr else " "
            you = "*" if p["name"] == viewer_name else ""
            label = pad_right(f"{marker}{p['name']}{you}", 19)

            cells = []
            for c_idx in range(5):
                g_cnt = p["gems"][c_idx]
                b_cnt = p["bonuses"][c_idx]
                cells.append(pad_right(f"{g_cnt}+{b_cnt}", 6))
            cells.append(pad_right(f"{p['gold']}+0", 6))

            tok_str = f"{p['total_tokens']:>2}/10"
            sc_str = f"{p['score']:>2}pt ({p['purchased_count']}c)"
            lines.append(
                box_line(
                    f"{label}{'  '.join(cells)}  {tok_str}   {sc_str}",
                    w,
                )
            )

            reserved = p.get("reserved") or []
            for r_idx, r in enumerate(reserved, 1):
                if r.get("hidden"):
                    desc = f"R{r_idx}: [Blind Tier-{r['tier']}]"
                else:
                    tag = " (blind)" if r.get("blind") else ""
                    desc = (
                        f"R{r_idx}: [T{r['tier']} {_TEXT_TAGS[r['bonus']]} "
                        f"{r['points']}pt | cost: {_format_costs(r['cost'])}{tag}]"
                    )
                lines.append(box_line("   Reserved " + desc, w))

        # Action prompt hint for sub-phases or end of game
        if view.get("is_over") and view.get("result"):
            lines.append(box_divider(w, "="))
            lines.append(
                box_line(
                    f"\033[33;1m{view['result'].get('summary', 'Game Over')}\033[0m",
                    w,
                )
            )
        elif current == viewer_name:
            if phase == "DISCARD_GEMS":
                lines.append(
                    box_line(
                        f"\033[33;1mAction Required:\033[0m Discard {view.get('excess_gems')} "
                        "excess gem(s) -> e.g. 'discard r u'",
                        w,
                    )
                )
            elif phase == "CHOOSE_NOBLE":
                choices = ", ".join(str(i) for i in view.get("eligible_nobles", []))
                lines.append(
                    box_line(
                        f"\033[33;1mAction Required:\033[0m Choose visiting noble "
                        f"({choices}) -> e.g. 'noble {choices.split(',')[0]}'",
                        w,
                    )
                )

        lines.append(box_divider(w, "="))
        return "\n".join(lines)

    def parse_command(
        self,
        tokens: List[str],
        view: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not tokens:
            raise CommandParseError("Empty game command. Type 'help' for instructions.")

        cmd = tokens[0].lower()
        args = tokens[1:]

        if cmd in ("take", "t"):
            if not args:
                raise CommandParseError("Usage: take <c1> [c2] [c3]  (colors: w u g r b)")
            return {"type": "take_gems", "colors": args}

        if cmd in ("buy", "b"):
            if len(args) != 2:
                raise CommandParseError("Usage: buy <tier 1-3> <slot 1-4>")
            return {
                "type": "buy_board",
                "tier": self._to_int(args[0], "tier"),
                "slot": self._to_int(args[1], "slot"),
            }

        if cmd in ("reserve", "res", "u"):
            if len(args) not in (1, 2):
                raise CommandParseError(
                    "Usage: reserve <tier 1-3> [slot 1-4]  (omit slot to blind-draw from deck)"
                )
            tier = self._to_int(args[0], "tier")
            slot = self._to_int(args[1], "slot") if len(args) == 2 else None
            return {"type": "reserve", "tier": tier, "slot": slot}

        if cmd in ("redeem", "r"):
            if len(args) > 1:
                raise CommandParseError("Usage: redeem [reserved_index 1-3]")
            idx = self._to_int(args[0], "index") if args else 1
            return {"type": "buy_reserved", "index": idx}

        if cmd in ("discard", "d"):
            if not args:
                raise CommandParseError("Usage: discard <c1> [c2...]  (colors: w u g r b y)")
            return {"type": "discard_gems", "colors": args}

        if cmd in ("noble", "n"):
            if len(args) != 1:
                raise CommandParseError("Usage: noble <noble_number>")
            return {"type": "choose_noble", "index": self._to_int(args[0], "noble_number")}

        if cmd in ("pass", "p"):
            return {"type": "pass"}

        raise CommandParseError(
            f"Unknown game command '{cmd}'. Type 'help' to see Splendor commands."
        )

    def help_text(self) -> str:
        return "\n".join(
            [
                "Splendor Commands (Colors: w=White, u=Blue, g=Green, r=Red, b=Black, y=Gold):",
                "  take <c1> <c2> <c3>   (or 't') Take 3 distinct gems, e.g. 'take r u g'",
                "  take <c> <c>          (or 't') Take 2 identical gems (needs >=4 in bank), e.g. 'take r r'",
                "  buy <tier> <slot>     (or 'b') Buy face-up card (tier 1-3, slot 1-4), e.g. 'buy 1 2'",
                "  reserve <tier> [slot] (or 'u') Reserve face-up card or omit slot to blind-draw + 1 Gold",
                "  redeem [1-3]          (or 'r') Buy one of your reserved cards, e.g. 'redeem 1'",
                "  discard <c1> [c2...]  (or 'd') Discard excess tokens down to 10",
                "  noble <index>         (or 'n') Pick a noble when qualifying for more than one",
                "  pass                  (or 'p') Pass your turn",
                "  board                          Re-display the current game board",
                "  chat <msg>                     Send chat message to room",
                "  leave / quit                   Forfeit and leave the current game",
            ]
        )

    @staticmethod
    def _to_int(raw: str, name: str) -> int:
        try:
            return int(raw)
        except ValueError as exc:
            raise CommandParseError(f"'{name}' must be an integer, got '{raw}'") from exc
