"""Interactive Textual board widget for Splendor (keyboard + mouse clickable)."""

from typing import Any, Dict, List, Sequence

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.markup import escape
from textual.widgets import Button, Static

from .base import GameActionRequested, GameTUIWidget, TUI_GAME_REGISTRY

_CODES = ("W", "U", "G", "R", "B", "Y")
_LOWER_CODES = ("w", "u", "g", "r", "b", "y")
_RICH_TAGS = (
    "[bold black on white] W [/]",
    "[bold white on blue] U [/]",
    "[bold black on green] G [/]",
    "[bold white on red] R [/]",
    "[bold white on grey23] B [/]",
    "[bold black on gold1] Y [/]",
)
_RICH_INLINE = (
    "[bold white]W[/]",
    "[bold dodger_blue1]U[/]",
    "[bold green]G[/]",
    "[bold red]R[/]",
    "[bold grey70]B[/]",
    "[bold gold1]Y[/]",
)


def _rich_costs(cost: Sequence[int]) -> str:
    parts = [f"{amt}{_RICH_INLINE[idx]}" for idx, amt in enumerate(cost) if amt > 0]
    return " ".join(parts) if parts else "0"


@TUI_GAME_REGISTRY.register
class SplendorTUIView(GameTUIWidget):
    """Interactive Splendor board supporting gem staging, card buy/reserve, and sub-phases."""

    game_name = "Splendor"

    DEFAULT_CSS = """
    SplendorTUIView {
        height: 1fr;
        padding: 0 1;
    }
    #spl-banner {
        background: $panel;
        padding: 0 1;
        margin-bottom: 1;
        text-style: bold;
    }
    #spl-subphase-bar {
        height: auto;
        background: $warning 20%;
        border: tall $warning;
        padding: 0 1;
        margin-bottom: 1;
        align: left middle;
    }
    #spl-subphase-bar Button {
        min-width: 10;
        margin-right: 1;
    }
    #spl-nobles-bar {
        padding: 0 1;
        margin-bottom: 1;
        background: $surface;
    }
    #spl-bank-row {
        height: auto;
        margin-bottom: 1;
        align: left middle;
    }
    #spl-bank-row Button {
        min-width: 11;
        margin-right: 1;
    }
    #lbl-gold-bank {
        width: auto;
        padding: 0 1;
        content-align: center middle;
    }
    .tier-row {
        height: auto;
        margin-bottom: 1;
    }
    .card-box {
        width: 1fr;
        height: auto;
        border: round $primary-background-lighten-2;
        padding: 0 1;
        margin-right: 1;
    }
    .deck-box {
        width: 16;
        border: dashed $secondary;
    }
    .card-actions {
        height: auto;
        margin-top: 0;
    }
    .card-actions Button {
        min-width: 6;
        width: 1fr;
        margin-right: 1;
    }
    #spl-players-table {
        background: $surface;
        border: solid $panel;
        padding: 0 1;
        margin-bottom: 1;
    }
    #spl-reserved-row {
        height: auto;
        align: left middle;
        margin-bottom: 1;
    }
    #spl-reserved-row Button {
        min-width: 18;
        margin-right: 1;
    }
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._staged_gems: List[int] = []
        self._latest_view: Dict[str, Any] = {}
        self._viewer_name: str = ""

    def compose(self) -> ComposeResult:
        yield Static("Waiting for Splendor game state...", id="spl-banner")

        with Horizontal(id="spl-subphase-bar"):
            yield Static("", id="spl-subphase-hint")
            for c_idx in range(6):
                yield Button(
                    f"Drop {_CODES[c_idx]}",
                    id=f"btn-discard-{c_idx}",
                    variant="warning",
                )
            for n_idx in range(1, 6):
                yield Button(
                    f"Noble #{n_idx}",
                    id=f"btn-noble-{n_idx}",
                    variant="success",
                )

        yield Static("", id="spl-nobles-bar")

        with Horizontal(id="spl-bank-row"):
            for c_idx in range(5):
                yield Button(f"{_CODES[c_idx]}:0", id=f"btn-gem-{c_idx}")
            yield Static("Y:0", id="lbl-gold-bank")
            yield Button("Take", id="btn-take-confirm", variant="primary")
            yield Button("Clear", id="btn-take-clear")
            yield Button("Pass", id="btn-pass")

        for tier in (3, 2, 1):
            with Horizontal(classes="tier-row"):
                with Vertical(classes="card-box deck-box"):
                    yield Static(f"Tier {tier}\n0 left", id=f"lbl-deck-{tier}")
                    yield Button("Blind Rsv", id=f"btn-blind-{tier}")
                for slot in range(1, 5):
                    with Vertical(classes="card-box"):
                        yield Static("", id=f"lbl-card-{tier}-{slot}")
                        with Horizontal(classes="card-actions"):
                            yield Button("Buy", id=f"btn-buy-{tier}-{slot}", variant="success")
                            yield Button("Rsv", id=f"btn-res-{tier}-{slot}")

        yield Static("", id="spl-players-table")

        with Horizontal(id="spl-reserved-row"):
            yield Static("Your Reserved: ", id="lbl-reserved-title")
            for r_idx in range(1, 4):
                yield Button(f"R{r_idx} (empty)", id=f"btn-redeem-{r_idx}", variant="primary")

    def on_mount(self) -> None:
        if self._latest_view:
            self._apply_view_to_dom()

    def update_game_view(self, view: Dict[str, Any], viewer_name: str) -> None:
        self._latest_view = view
        self._viewer_name = viewer_name
        if self.is_mounted:
            self._apply_view_to_dom()

    def _apply_view_to_dom(self) -> None:
        view = self._latest_view
        viewer_name = self._viewer_name

        is_over = bool(view.get("is_over"))
        current = view.get("current_player") or "-"
        phase = str(view.get("phase", "MAIN"))
        is_my_turn = (current == viewer_name) and not is_over
        main_turn = is_my_turn and phase == "MAIN"

        if not main_turn:
            self._staged_gems.clear()

        # 1. Banner
        round_no = view.get("round", 1)
        goal = view.get("winning_score", 15)
        final_tag = " [bold red]\\[FINAL ROUND][/]" if view.get("final_round") else ""
        if is_over and view.get("result"):
            status_tag = f"[bold gold1]{escape(str(view['result'].get('summary', 'Game Over')))}[/]"
        elif is_my_turn:
            status_tag = "[bold green]YOUR TURN[/]"
        else:
            status_tag = f"Turn: [bold]{escape(str(current))}[/]"
        self.query_one("#spl-banner", Static).update(
            f"SPLENDOR  |  Round {round_no}{final_tag}  |  Goal: {goal}pt  |  Phase: {phase}  |  {status_tag}"
        )

        # Find viewer player state
        my_player = next(
            (p for p in (view.get("players") or []) if p["name"] == viewer_name),
            None,
        )

        # 2. Sub-phase bar (DISCARD_GEMS / CHOOSE_NOBLE)
        sub_bar = self.query_one("#spl-subphase-bar", Horizontal)
        if phase in ("DISCARD_GEMS", "CHOOSE_NOBLE") and not is_over:
            sub_bar.display = True
            eligible = set(view.get("eligible_nobles") or [])
            if phase == "DISCARD_GEMS":
                excess = view.get("excess_gems", 0)
                self.query_one("#spl-subphase-hint", Static).update(
                    f"[bold yellow]Discard {excess} token(s): [/]"
                )
            else:
                self.query_one("#spl-subphase-hint", Static).update(
                    "[bold green]Choose visiting Noble: [/]"
                )

            for c_idx in range(6):
                btn = self.query_one(f"#btn-discard-{c_idx}", Button)
                btn.display = phase == "DISCARD_GEMS"
                held = (
                    (my_player["gold"] if c_idx == 5 else my_player["gems"][c_idx])
                    if my_player
                    else 0
                )
                btn.label = f"Drop {_CODES[c_idx]} ({held})"
                btn.disabled = not (is_my_turn and held > 0)

            for n_idx in range(1, 6):
                btn = self.query_one(f"#btn-noble-{n_idx}", Button)
                btn.display = (phase == "CHOOSE_NOBLE") and (n_idx in eligible)
                btn.disabled = not is_my_turn
        else:
            sub_bar.display = False

        # 3. Nobles row
        nobles = view.get("nobles") or []
        if nobles:
            n_parts = [
                f"[bold]#{idx}[/] [gold1]{n['points']}pt[/]({_rich_costs(n['cost'])})"
                for idx, n in enumerate(nobles, 1)
            ]
            self.query_one("#spl-nobles-bar", Static).update("Nobles:  " + "   ".join(n_parts))
        else:
            self.query_one("#spl-nobles-bar", Static).update("Nobles:  (none remaining)")

        # 4. Bank & Gem staging controls
        self._refresh_bank_controls(view, main_turn)

        # 5. Card tiers (3 -> 1)
        board = view.get("board") or {}
        decks = view.get("deck_counts") or {}
        can_reserve_more = bool(my_player and len(my_player.get("reserved", [])) < 3)
        for tier in (3, 2, 1):
            rem = int(decks.get(str(tier), 0))
            self.query_one(f"#lbl-deck-{tier}", Static).update(
                f"[bold]Tier {tier}[/]\nDeck: {rem}"
            )
            blind_btn = self.query_one(f"#btn-blind-{tier}", Button)
            blind_btn.disabled = not (main_turn and rem > 0 and can_reserve_more)

            cards = board.get(str(tier)) or []
            for slot in range(1, 5):
                lbl = self.query_one(f"#lbl-card-{tier}-{slot}", Static)
                buy_btn = self.query_one(f"#btn-buy-{tier}-{slot}", Button)
                res_btn = self.query_one(f"#btn-res-{tier}-{slot}", Button)
                if slot <= len(cards):
                    c = cards[slot - 1]
                    lbl.update(
                        f"#{slot} {_RICH_TAGS[c['bonus']]} [bold]{c['points']}pt[/]\n"
                        f"Cost: {_rich_costs(c['cost'])}"
                    )
                    buy_btn.disabled = not main_turn
                    res_btn.disabled = not (main_turn and can_reserve_more)
                else:
                    lbl.update(f"#{slot} [dim](empty)[/]\n-")
                    buy_btn.disabled = True
                    res_btn.disabled = True

        # 6. Players summary & viewer's reserved redeem buttons
        p_lines = [
            "[bold]Player             W     U     G     R     B     Y    Tokens  Score[/]"
        ]
        for p in view.get("players") or []:
            mark = ">" if (p["name"] == current and not is_over) else " "
            you = "*" if p["name"] == viewer_name else ""
            raw_name = f"{mark}{p['name']}{you}".ljust(18)
            name_col = escape(raw_name)
            cols = "  ".join(
                f"{p['gems'][i]}+{p['bonuses'][i]}".ljust(4) for i in range(5)
            )
            gold_col = f"{p['gold']}+0".ljust(4)
            tok_col = f"{p['total_tokens']:>2}/10"
            sc_col = f"{p['score']:>2}pt ({p['purchased_count']}c)"
            prefix_style = "[bold green]" if (p["name"] == current and not is_over) else ""
            suffix_style = "[/]" if prefix_style else ""
            p_lines.append(
                f"{prefix_style}{name_col}{suffix_style} {cols}  {gold_col}  {tok_col}   {sc_col}"
            )
            for r_i, r in enumerate(p.get("reserved") or [], 1):
                if r.get("hidden"):
                    p_lines.append(f"   [dim]R{r_i}: \\[Blind Tier-{r['tier']}][/]")
                else:
                    btag = " (blind)" if r.get("blind") else ""
                    p_lines.append(
                        f"   R{r_i}: \\[T{r['tier']} {_RICH_INLINE[r['bonus']]} "
                        f"{r['points']}pt | {_rich_costs(r['cost'])}{btag}]"
                    )
        self.query_one("#spl-players-table", Static).update("\n".join(p_lines))

        my_res = (my_player.get("reserved") or []) if my_player else []
        for r_idx in range(1, 4):
            btn = self.query_one(f"#btn-redeem-{r_idx}", Button)
            if r_idx <= len(my_res):
                r = my_res[r_idx - 1]
                btn.label = f"Redeem R{r_idx} (T{r['tier']} {_CODES[r['bonus']]} {r['points']}pt)"
                btn.disabled = not main_turn
            else:
                btn.label = f"R{r_idx} (empty)"
                btn.disabled = True

    def _refresh_bank_controls(self, view: Dict[str, Any], main_turn: bool) -> None:
        bank = view.get("bank") or {"gems": [0] * 5, "gold": 0}
        gems = bank.get("gems") or [0] * 5
        gold = int(bank.get("gold", 0))

        for c_idx in range(5):
            picked = self._staged_gems.count(c_idx)
            pick_tag = f" [+{picked}]" if picked else ""
            btn = self.query_one(f"#btn-gem-{c_idx}", Button)
            btn.label = f"{_CODES[c_idx]}:{gems[c_idx]}{pick_tag}"
            btn.variant = "warning" if picked else "default"
            btn.disabled = not (main_turn and gems[c_idx] > 0)

        self.query_one("#lbl-gold-bank", Static).update(f"{_RICH_TAGS[5]} x{gold}")

        confirm_btn = self.query_one("#btn-take-confirm", Button)
        clear_btn = self.query_one("#btn-take-clear", Button)
        pass_btn = self.query_one("#btn-pass", Button)

        if self._staged_gems:
            picked_str = " ".join(_CODES[c] for c in self._staged_gems)
            confirm_btn.label = f"Take ({picked_str})"
            confirm_btn.disabled = not main_turn
            clear_btn.disabled = not main_turn
        else:
            confirm_btn.label = "Take"
            confirm_btn.disabled = True
            clear_btn.disabled = True
        pass_btn.disabled = not main_turn

    def _toggle_stage_gem(self, c_idx: int) -> None:
        bank_gems = (self._latest_view.get("bank") or {}).get("gems") or [0] * 5
        avail = int(bank_gems[c_idx])
        if avail <= 0:
            return

        if c_idx not in self._staged_gems:
            if len(self._staged_gems) == 2 and self._staged_gems[0] == self._staged_gems[1]:
                self._staged_gems = [c_idx]
            elif len(self._staged_gems) < 3:
                self._staged_gems.append(c_idx)
            else:
                self._staged_gems = [c_idx]
        else:
            if self._staged_gems == [c_idx] and avail >= 4:
                self._staged_gems = [c_idx, c_idx]
            else:
                self._staged_gems = [x for x in self._staged_gems if x != c_idx]

        is_my_turn = (
            self._latest_view.get("current_player") == self._viewer_name
            and not self._latest_view.get("is_over")
            and self._latest_view.get("phase") == "MAIN"
        )
        self._refresh_bank_controls(self._latest_view, is_my_turn)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("btn-gem-"):
            self._toggle_stage_gem(int(bid.split("-")[-1]))
            event.stop()
            return

        if bid == "btn-take-clear":
            self._staged_gems.clear()
            self._refresh_bank_controls(self._latest_view, True)
            event.stop()
            return

        if bid == "btn-take-confirm" and self._staged_gems:
            colors = [_LOWER_CODES[c] for c in self._staged_gems]
            self._staged_gems.clear()
            self._refresh_bank_controls(self._latest_view, True)
            self.post_message(GameActionRequested({"type": "take_gems", "colors": colors}))
            event.stop()
            return

        if bid == "btn-pass":
            self.post_message(GameActionRequested({"type": "pass"}))
            event.stop()
            return

        if bid.startswith("btn-buy-"):
            _, _, tier_s, slot_s = bid.split("-")
            self.post_message(
                GameActionRequested(
                    {"type": "buy_board", "tier": int(tier_s), "slot": int(slot_s)}
                )
            )
            event.stop()
            return

        if bid.startswith("btn-res-"):
            _, _, tier_s, slot_s = bid.split("-")
            self.post_message(
                GameActionRequested(
                    {"type": "reserve", "tier": int(tier_s), "slot": int(slot_s)}
                )
            )
            event.stop()
            return

        if bid.startswith("btn-blind-"):
            tier = int(bid.split("-")[-1])
            self.post_message(
                GameActionRequested({"type": "reserve", "tier": tier, "slot": None})
            )
            event.stop()
            return

        if bid.startswith("btn-redeem-"):
            idx = int(bid.split("-")[-1])
            self.post_message(
                GameActionRequested({"type": "buy_reserved", "index": idx})
            )
            event.stop()
            return

        if bid.startswith("btn-discard-"):
            c_idx = int(bid.split("-")[-1])
            self.post_message(
                GameActionRequested({"type": "discard_gems", "colors": [_LOWER_CODES[c_idx]]})
            )
            event.stop()
            return

        if bid.startswith("btn-noble-"):
            n_idx = int(bid.split("-")[-1])
            self.post_message(
                GameActionRequested({"type": "choose_noble", "index": n_idx})
            )
            event.stop()
            return
