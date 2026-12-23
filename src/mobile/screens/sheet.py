"""A character's sheet: overview, stats, skills, actions (forms, elements, shapeshifts, Actions — with the
same pickers as the desktop sheet) and locker. Tabs the DM has locked can't be opened, as on desktop:
the lock is only ever changed from the DM's side (DemonCharacter.set_tab_locked)."""
from __future__ import annotations

from weakref import WeakKeyDictionary

from kivy.metrics import dp
from kivy.utils import escape_markup

from core.attack_forms import available_forms, innate_form, is_custom_form
from core.battle_setup import display_name
from core.constants import ABILITY_SCORES, ALL_SKILLS, CHARACTER_SHEET_TABS, SKILL_ABILITIES
from core.cpu.levels import MAX_CPU_LEVEL, level_for
from core.demons import DEMON_TYPES
from core.describe import (AFFINITY_COLORS, AFFINITY_EFFECTS, action_badges, affinity_note, affinity_rows,
                           demon_type_summary, size_text, traversal_effects)
from core.i18n import t
from core.models import Action, AttackForm, DemonCharacter, Item
from core.shapeshifts import SHAPESHIFT_POOL, with_article
from core.species import KNOWABLE_ELEMENTS
from core.validation import skill_rank_text
from mobile import theme
from mobile.screens.base import Page
from kivy.uix.textinput import TextInput
from mobile.widgets import Bar, Btn, Chip, Column, Flow, Picker, Row, Text, card, heading, hint, search_box

# How many "add a shapeshift" matches to list at once (there are ~250).
SHAPESHIFT_MATCHES = 12


class SheetScreen(Page):
    character: DemonCharacter | None = None
    tab = "overview"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.shape_search = ""

    def refresh(self) -> None:
        self.title_text = display_name(self.character) if self.character else ""
        if self.tab not in CHARACTER_SHEET_TABS:
            self.tab = "overview"
        super().refresh()

    def select(self, tab: str) -> None:
        if self.character and tab in self.character.locked_tabs:
            self.app.notify("The DM has locked this tab.", "warning")
            return
        self.tab = tab
        self.scroll.scroll_y = 1
        self.refresh()

    def warn(self, exc: Exception) -> None:
        self.app.notify(str(exc), "warning")

    # ── Layout ───────────────────────────────────────────────────────────────────

    def build_body(self, body: Column) -> None:
        c = self.character
        if c is None:
            body.add_widget(hint(t("no_character_selected")))
            return
        tabs = Flow(spacing=dp(6))
        for tab in CHARACTER_SHEET_TABS:
            locked = tab in c.locked_tabs
            tabs.add_widget(Chip(t(tab) + ("  [locked]" if locked else ""), active=tab == self.tab,
                                 on_press=lambda tab=tab: self.select(tab)))
        body.add_widget(tabs)
        if self.tab in c.locked_tabs:
            body.add_widget(hint("The DM has locked this tab."))
            return
        {"stats": self.stats, "experience": self.experience, "skills": self.skills, "actions": self.actions,
         "locker": self.locker}.get(self.tab, self.overview)(body, c)

    # ── Overview ─────────────────────────────────────────────────────────────────

    def overview(self, body: Column, c: DemonCharacter) -> None:
        side = "for the party" if c.ally else "against the party"
        body.add_widget(Text(f"{c.role} — fights {side}", color=theme.BLUE, size=theme.SMALL, bold=True))
        if c.is_cpu:
            levels = {n: f"Level {n}: {level_for(n).name}" for n in range(1, MAX_CPU_LEVEL + 1)}
            if c.CPU_diff not in levels:
                levels[c.CPU_diff] = f"Level {c.CPU_diff} (plays as {MAX_CPU_LEVEL})"
            body.add_widget(Picker(levels, c.CPU_diff, lambda level: setattr(c, "CPU_diff", level)))
        if not c.ally:
            body.add_widget(Picker({"explode": "Explodes at 0 health", "knock_out": "Knocked out at 0 health"},
                                   c.on_defeat, lambda value: setattr(c, "on_defeat", value)))
        if c.dead:
            body.add_widget(Text("DEAD — died in battle; can't fight any more", color=theme.RED, size=theme.SMALL,
                                 bold=True))
        species = c.species + (f" / {c.secondary_species}" if c.secondary_species else "")
        section(body, t("species"), species)
        if c.secondary_species:
            body.add_widget(hint("The primary species (first) determines abilities; the secondary is lineage only."))
        data = c.species_data
        if data is not None:
            if data.intro():
                body.add_widget(Text(data.intro(), color=theme.BLUE, size=theme.SMALL, bold=True))
            lore = data.lore()
            if lore:
                body.add_widget(Text(lore, color=theme.rgba("#777777"), size=theme.SMALL))
        section(body, t("background"), getattr(c, "background", ""))
        section(body, t("appearance"), getattr(c, "appearance", ""))
        section(body, "Attacks per turn", str(c.attack_limit))
        control = "can't be controlled" if c.control_cost is None else f"{c.control_cost} AP"
        section(body, "Puppeteer control cost", control)
        section(body, "Puppeteer roll difficulty (Charisma)", str(c.puppet_difficulty))
        if c.current_demon_type is not None:
            body.add_widget(demon_stats_hint(c))

    # ── Stats & skills ───────────────────────────────────────────────────────────

    def stats(self, body: Column, c: DemonCharacter) -> None:
        demon = c.current_demon_type is not None
        if demon:
            body.add_widget(demon_stats_hint(c))

        def exp(stat: str) -> int | None:
            return None if demon else getattr(c, f"{stat}_exp")

        body.add_widget(heading(t("battle_stats")))
        stat_row(body, t("health"), c.max_health, exp("health"), current=c.health)
        for stat in ("strength", "defense", "speed", "technique", "support"):
            stat_row(body, t(stat), getattr(c, stat), exp(stat))
        body.add_widget(heading(t("ability_scores")))
        for stat in ABILITY_SCORES:
            stat_row(body, t(stat), getattr(c, stat), exp(stat))
        body.add_widget(heading("Elemental affinities"))
        note = affinity_note(c)
        if note:
            body.add_widget(hint(note))
        for element, affinity in affinity_rows(c):  # how each element's hits affect them, read-only
            row = Row(height=dp(30))
            row.add_widget(Text(element.title(), size=theme.BODY - 1))
            row.add_widget(Text(affinity.upper(), color=theme.rgba(AFFINITY_COLORS.get(affinity, "#666666")), bold=True,
                                size=theme.SMALL, size_hint_x=None, width=dp(70)))
            row.add_widget(Text(AFFINITY_EFFECTS.get(affinity, ""), color=theme.DIMMER, size=theme.SMALL,
                                size_hint_x=None, width=dp(150), align="right"))
            body.add_widget(row)

    def skills(self, body: Column, c: DemonCharacter) -> None:
        body.add_widget(hint(f"Proficiency bonus: +{c.proficency_bonus} per rank (½ = half, rounded down), plus any custom bonus. "
                             "Ranks and bonuses are set by the DM."))
        if c.current_demon_type is not None:
            body.add_widget(demon_stats_hint(c))
        for skill in ALL_SKILLS:
            row = Row(height=dp(34))
            row.add_widget(Text(skill, size=theme.BODY - 1))
            ability = Text(SKILL_ABILITIES[skill][:3].upper(), color=theme.DIM, size=theme.SMALL, size_hint_x=None,
                           width=dp(40))
            row.add_widget(ability)
            rank, extra = c.proficencies[skill], c.skill_bonuses.get(skill, 0)
            notes = [f"rank {skill_rank_text(rank)}"] * bool(rank) + [f"{extra:+d}"] * bool(extra)  # (+N: its custom bonus)
            row.add_widget(Text(" ".join(notes), color=theme.DIMMER, size=theme.SMALL,
                                size_hint_x=None, width=dp(76)))
            row.add_widget(Text(f"{c.get_skill_bonus(skill):+d}", color=theme.RED, bold=True, align="right",
                                size_hint_x=None, width=dp(40)))
            body.add_widget(row)

    # ── Actions tab ──────────────────────────────────────────────────────────────

    def actions(self, body: Column, c: DemonCharacter) -> None:
        body.add_widget(heading("Attack forms"))
        forms = [f for f in c.known_forms if isinstance(f, AttackForm)]
        if c.current_demon_type is not None:
            forms = c.attack_forms  # a Demon's two attacks come from its type, not known_forms
        if not forms:
            body.add_widget(hint(t("no_actions")))
        for f in forms:
            entry = card()
            title = f.name + (" (melee)" if f.is_melee and not f.is_traversal else "")
            built_in = innate_form(f.name, c.species) is not None
            custom = c.current_demon_type is None and is_custom_form(f)
            title += "  (own version)" if custom and built_in else "  (custom)" if custom else \
                " — built in" if built_in else ""
            entry.add_widget(Text(title, bold=True))
            if f.description:
                entry.add_widget(Text(f.description, color=theme.DIM, size=theme.SMALL))
            entry.add_widget(Text("   ".join(form_badges(f)), color=theme.rgba("#aaaaaa"), size=theme.SMALL))
            if custom and not c.actions_locked:  # (made on the desktop: there's no creator here)
                def remove(name=f.name) -> None:
                    c.forget_form(name)
                    self.refresh()

                entry.add_widget(Btn("Back to the ordinary one" if built_in else "Remove", remove, primary=False,
                                     color=theme.DIM))
            body.add_widget(entry)
        self.form_picker(body, c)
        self.traversal_picker(body, c)
        self.demon_type_picker(body, c)
        self.element_picker(body, c)
        self.shapeshift_picker(body, c)
        self.action_list(body, c)

    def form_picker(self, body: Column, c: DemonCharacter) -> None:
        species = c.species_data
        if not (species and species.form_pool):
            return
        pool = available_forms(species.form_pool, species.name)
        if not pool:
            return  # what the species has is built in; anything else is a custom form, listed above
        body.add_widget(heading("Known weapons" if species.form_pool == "weapons" else "Known forms"))
        owned = {f.name for f in c.known_forms}
        limit = c.form_limit
        if limit is None:
            body.add_widget(hint("Tap a form to add or remove it."))
        else:
            over = f" — over the limit by {len(owned) - limit}" if len(owned) > limit else ""
            body.add_widget(hint(f"{a_species(species)} with {c.strength} strength can have {limit} "
                                 f"(one per 25 strength, at most 8) — has {len(owned)}{over}."))
        chips = Flow()
        for name in pool:
            def toggle(name=name, has=name in owned) -> None:
                try:
                    c.forget_form(name) if has else c.learn_form(name)
                except ValueError as exc:
                    self.warn(exc)
                self.refresh()

            chips.add_widget(Chip(name, active=name in owned, on_press=toggle))
        body.add_widget(chips)

    def demon_type_picker(self, body: Column, c: DemonCharacter) -> None:
        """Demons only: which demon type it is, which decides its two attacks."""
        species = c.species_data
        if not (species and species.uses_demon_types):
            return
        body.add_widget(heading("Demon type"))
        body.add_widget(hint(
            f"{a_species(species)}'s only attacks are its type's light one (uses 1 attack) and strong one (uses 2"
            f"{'' if c.attack_limit >= 2 else ' - with 1 attack per turn it can never use it'})."))
        if c.demon_type and c.current_demon_type is None:
            body.add_widget(hint(f"{c.demon_type!r} isn't a demon type any more: it has no attacks until you pick one."))
        chips = Flow()
        for name in DEMON_TYPES:
            def pick(name=name) -> None:
                c.set_demon_type(name)
                self.refresh()

            chips.add_widget(Chip(name, active=c.demon_type == name, on_press=pick))
        body.add_widget(chips)
        current = c.current_demon_type
        if current is not None:
            if current.description:
                body.add_widget(hint(current.description))
            body.add_widget(Text(demon_type_summary(current), color=theme.DIM, size=theme.SMALL))

    def traversal_picker(self, body: Column, c: DemonCharacter) -> None:
        forms = c.traversal_forms
        if not forms:
            return
        body.add_widget(heading("Current traversal form"))
        body.add_widget(hint("The form used for getting around the map. In a battle it can be changed once per turn."))
        chips = Flow()
        for name in [None, *(f.name for f in forms)]:
            def pick(name=name) -> None:
                c.set_traversal_form(name)
                self.refresh()

            chips.add_widget(Chip(name or "None", active=c.traversal_form == name, on_press=pick))
        body.add_widget(chips)

    def element_picker(self, body: Column, c: DemonCharacter) -> None:
        body.add_widget(heading("Known elements"))
        species = c.species_data
        if c.current_demon_type is not None:
            body.add_widget(hint(f"A demon knows its type's elements ({c.demon_type}): they're set in its file in "
                                 f"demons/. {', '.join(c.known_elements) or 'None'}."))
            if c.element_affinities:
                body.add_widget(hint("Affinities: " + ", ".join(f"{e} {a}" for e, a in c.element_affinities.items())
                                     + "."))
            return
        innate = bool(species and species.innate_elements)
        if innate:
            body.add_widget(hint(f"{a_species(species)} knows every element."))
        elif species:
            body.add_widget(hint(f"Tap an element to toggle it. {a_species(species)} can know at most "
                                 f"{species.max_elements}."))
        known = set(c.known_elements)
        chips = Flow()
        for element in KNOWABLE_ELEMENTS:
            def toggle(element=element, is_known=element in known) -> None:
                if innate:
                    return
                wanted = [e for e in c.known_elements if e != element] + ([] if is_known else [element])
                try:
                    c.set_known_elements(wanted)
                except ValueError as exc:
                    self.warn(exc)
                self.refresh()

            chips.add_widget(Chip(element, active=element in known, on_press=toggle))
        body.add_widget(chips)

    def shapeshift_picker(self, body: Column, c: DemonCharacter) -> None:
        species = c.species_data
        if not (species and species.collects_shapeshifts):
            return
        body.add_widget(heading("Shapeshift forms"))
        body.add_widget(hint("Gained by killing something; one form per species — the first one stays. "
                             "Tap one to remove it."))
        chips = Flow()
        if not c.shapeshift_forms:
            body.add_widget(hint("None yet."))
        for name in c.shapeshift_forms:
            def remove(name=name) -> None:
                c.forget_shapeshift(name)
                self.refresh()

            chips.add_widget(Chip(name, active=True, on_press=remove))
        body.add_widget(chips)

        body.add_widget(heading("Add a shapeshift"))
        matches = Flow()

        def show_matches(text: str) -> None:
            self.shape_search = text
            matches.clear_widgets()
            needle = text.strip().lower()
            if not needle:
                return
            found = [(name, shape) for name, shape in SHAPESHIFT_POOL.items()
                     if needle in name.lower() and name not in c.shapeshift_forms]
            for name, shape in found[:SHAPESHIFT_MATCHES]:
                def add(name=name) -> None:
                    c.learn_shapeshift(name)
                    self.shape_search = ""
                    self.refresh()

                matches.add_widget(Chip(f"{name} ({shape.kind}, {size_text(shape)})", active=False, on_press=add))
            if len(found) > SHAPESHIFT_MATCHES:
                matches.add_widget(Text(f"…and {len(found) - SHAPESHIFT_MATCHES} more — keep typing",
                                        color=theme.DIMMER, size=theme.SMALL, italic=True))

        box = search_box("Search shapeshifts (e.g. wolf)", show_matches)
        body.add_widget(box)
        body.add_widget(matches)
        if self.shape_search:
            box.text = self.shape_search  # fills the matches back in after a refresh

        usable = [name for name in c.shapeshift_forms if name in SHAPESHIFT_POOL]
        if usable:
            body.add_widget(heading("Current shape"))
            body.add_widget(hint("The shape it's in. In a battle it can be changed once per turn."))
            shapes = Flow()
            for name in [None, *usable]:
                def pick(name=name) -> None:
                    c.set_shapeshift(name)
                    self.refresh()

                shapes.add_widget(Chip(name or "Own body", active=c.shapeshift == name, on_press=pick))
            body.add_widget(shapes)

    def action_list(self, body: Column, c: DemonCharacter) -> None:
        body.add_widget(heading("Actions"))
        actions = [a for a in c.actions if isinstance(a, Action)]
        if not actions:
            body.add_widget(hint(t("no_actions")))
        is_demon = c.current_demon_type is not None
        locked = c.actions_locked  # the DM's lock (DemonCharacter.set_actions_locked): see them, change nothing
        for a in actions:
            custom = not is_demon and c.is_custom_action(a)
            entry = card()
            entry.add_widget(Text(a.name + ("  (custom)" if custom else ""), bold=True))
            if a.description:
                entry.add_widget(Text(a.description, color=theme.DIM, size=theme.SMALL))
            entry.add_widget(Text("   ".join(action_badges(a)), color=theme.rgba("#aaaaaa"), size=theme.SMALL))
            if custom and not locked:  # not in the pool's chips below, so it needs its own way off the sheet
                def remove(name=a.name) -> None:
                    c.forget_action(name)
                    self.refresh()

                entry.add_widget(Btn("Remove", remove, primary=False, color=theme.DIM))
            body.add_widget(entry)
        if c.current_demon_type is not None:
            body.add_widget(hint(f"A demon has its type's Actions ({c.demon_type}): they're set in its file in demons/."))
            return
        if locked:
            body.add_widget(hint("The DM has locked changes to this character's Actions. Ask them when you learn a "
                                 "new one."))
            return
        pool = c.equippable_actions()
        if not pool:
            return
        body.add_widget(heading("Add an action"))
        body.add_widget(hint("Tap an action to add or remove it. A multi-hit one can use a different element on "
                             "each hit: the first element is free, each other different one costs 1 more AP."))
        owned = {a.name for a in actions}
        chips = Flow()
        for name in pool:
            def toggle(name=name, has=name in owned) -> None:
                try:
                    c.forget_action(name) if has else c.learn_action(name)
                except ValueError as exc:
                    self.warn(exc)
                self.refresh()

            chips.add_widget(Chip(name, active=name in owned, on_press=toggle))
        body.add_widget(chips)

    # ── Locker ───────────────────────────────────────────────────────────────────

    def experience(self, body: Column, c: DemonCharacter) -> None:
        """Adding the exp the DM awards, one stat at a time (DemonCharacter.award_exp), with an undo."""
        if c.current_demon_type is not None:
            body.add_widget(demon_stats_hint(c))
            return
        body.add_widget(hint("When the DM awards experience, add it to the stat they name. Raising a stat by one "
                             "costs its current value + 1 exp; what's left over counts toward the next point."))
        undo = _EXP_UNDO.setdefault(c, [])

        def add(stat: str, box: TextInput) -> None:
            try:
                amount = int(box.text)
            except ValueError:
                amount = 0
            if amount < 1:
                self.app.notify("Enter a whole number of exp, 1 or more.", "warning")
                return
            before = (amount, c.exp_snapshot(stat))
            try:
                gained = c.award_exp(stat, amount)
            except ValueError as exc:
                self.warn(exc)
                return
            undo.append(before)
            value = c.max_health if stat == "health" else getattr(c, stat)
            self.app.notify(f"{t(stat)} +{amount} exp" + (f": up {gained:g} to {value:g}!" if gained else ""))
            self.refresh()

        def undo_last() -> None:
            amount, snapshot = undo.pop()
            c.restore_exp(snapshot)
            self.app.notify(f"Undid {t(snapshot[0])} +{amount} exp")
            self.refresh()

        if undo:
            body.add_widget(Btn(f"Undo {t(undo[-1][1][0])} +{undo[-1][0]} exp", undo_last, primary=False,
                                color=theme.DIM))
        for group, stats in ((t("battle_stats"), ("health", "strength", "defense", "speed", "technique", "support")),
                             (t("ability_scores"), ABILITY_SCORES)):
            body.add_widget(heading(group))
            for stat in stats:
                stat_row(body, t(stat), c.max_health if stat == "health" else getattr(c, stat), getattr(c, f"{stat}_exp"))
                row = Row(height=dp(40))
                box = TextInput(hint_text="exp", input_filter="int", multiline=False, background_color=theme.CARD_DARK,
                                foreground_color=theme.TEXT, cursor_color=theme.TEXT, hint_text_color=theme.DIMMER,
                                font_size=theme.BODY, padding=(dp(10), dp(10)))
                row.add_widget(box)
                row.add_widget(Btn("Add", lambda stat=stat, box=box: add(stat, box), width=dp(80)))
                body.add_widget(row)

    def locker(self, body: Column, c: DemonCharacter) -> None:
        credits = card()
        credits.add_widget(Text(f"Credits   [color=cc2222]{c.credits}¢[/color]", bold=True, markup=True))
        body.add_widget(credits)
        items = [i for i in c.locker if isinstance(i, Item)]
        if not items:
            body.add_widget(hint(t("empty_locker")))
        for item in items:
            entry = card()
            entry.add_widget(Text(f"{escape_markup(item.name)}   [color=aaaaaa]{item.value}¢[/color]", bold=True,
                                  markup=True))
            if item.description:
                entry.add_widget(Text(item.description, color=theme.DIM, size=theme.SMALL))
            body.add_widget(entry)


# What each character's Experience tab can undo (most recent last): (amount, exp_snapshot). Weak: a deleted
# character's undos go with it, rather than turning up on whoever gets its id next.
_EXP_UNDO: WeakKeyDictionary = WeakKeyDictionary()


def a_species(species) -> str:
    """"A Human", "An Origin"."""
    text = with_article(species.name)
    return text[:1].upper() + text[1:]


def section(body: Column, label: str, value: str) -> None:
    body.add_widget(heading(label))
    body.add_widget(Text(value or "—"))


def stat_row(body: Column, label: str, value: int, exp: int | None, current: int | None = None) -> None:
    """A stat and its exp bar (exp None: no bar, for a demon, which doesn't level up)."""
    row = Row(height=dp(26))
    row.add_widget(Text(label, size=theme.BODY - 1))
    row.add_widget(Text(f"{current:g}/{value:g}" if current is not None else f"{value:g}", color=theme.RED, bold=True,
                        align="right", size_hint_x=None, width=dp(70)))
    if exp is None:
        body.add_widget(row)
        return
    row.add_widget(Text(f"{exp:g}/{value + 1:g} exp", color=theme.DIMMER, size=theme.SMALL, align="right",
                        size_hint_x=None, width=dp(80)))
    body.add_widget(row)
    body.add_widget(Bar(min(exp / (value + 1), 1.0) if value >= 0 else 0.0))  # value + 1 exp raises it


def demon_stats_hint(c: DemonCharacter):
    return hint(f"A demon's stats, skills, elements and settings are its type's ({c.demon_type}): they're set in "
                f"its file in demons/, and demons don't level up.")


def form_badges(f: AttackForm) -> list[str]:
    if f.is_traversal:
        return ["traversal — for getting around the map", traversal_effects(f)]
    return [*([f"{f.type.lower()} form"] if hasattr(f, "type") else []),
            *([f"always {f.element}"] if f.element else []),
            f"range {f.range}", f"+{f.bonus}", f"dmg ×{f.damage_multiplier}",
            *([f"×{f.melee_damage_multiplier} up close"] if f.melee_damage_multiplier != 1 else []),
            f"heal ×{f.heal_multiplier}", f"{f.cost} attack(s)"]
