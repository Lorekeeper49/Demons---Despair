"""Forms: the pools in forms/, the forms a species always has, and what Dragonborn element forms and
Origin traversal forms do in battle. Battle tests build their own forms rather than reading the
placeholder numbers in forms/, so changing those can't break them."""
import asyncio
import json
import pickle
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import choices, foe, make, run, slash, strategy, tactics, use_dice
import core.attack_forms as A
from core.attack_forms import (
    ATTACK_FORM_POOL, ORIGIN_FORM_POOL, AttackForm, OriginForm, available_forms, filter_attack_forms,
    filter_origin_forms, innate_forms,
)
from core.battle import Battle, BattleType
from core.grid import Grid, SquareType
from core.models import Action, CPUAlly, CPUEnemy, DemonCharacter, DemonEnemy, character_from_dict
from core.species import ELEMENT_CHART, KNOWABLE_ELEMENTS

DIFFICULT, DANGEROUS, VOID = SquareType.DIFFICULT, SquareType.DANGEROUS, SquareType.EMPTY
WEAPON_USERS = ("Human", "Necrowitch", "Puppeteer")


def _weapons(*names):
    """Put made-up weapons in the pool for a while: the game has no ready-made ones."""
    return patch.dict(ATTACK_FORM_POOL, {name: AttackForm(name, "a test weapon") for name in names})


class Pools(unittest.TestCase):
    def test_weapons_are_built_in_not_picked(self):
        """On purpose: the only ready-made forms are the ones a species always has."""
        self.assertEqual([name for name, form in ATTACK_FORM_POOL.items() if not form.innate_for], [])
        for species in WEAPON_USERS:
            self.assertEqual(available_forms("weapons", species), {}, species)

    def test_a_weapon_put_in_the_pool_is_offered_to_every_weapon_user(self):
        with _weapons("Test Club"):
            for species in WEAPON_USERS:
                self.assertEqual(list(available_forms("weapons", species)), ["Test Club"])

    def test_nothing_with_gunpowder(self):
        for name, form in ATTACK_FORM_POOL.items():
            text = f"{name} {form.description}".lower()
            for word in ("gun", "bomb", "musket", "cannon", "pistol", "arquebus", "grenade", "powder"):
                self.assertNotIn(word, text, name)

    def test_origins_get_five_traversal_forms_and_one_attack(self):
        traversal = filter_origin_forms(species=["Origin"], form_type="TRAVERSAL")
        battle = filter_origin_forms(species=["Origin"], form_type="BATTLE")
        self.assertEqual(len(traversal), 5)
        self.assertEqual(len(battle), 1)
        [attack] = battle.values()
        self.assertEqual((attack.range, attack.innate_for, attack.element), (10, ["Origin"], None))
        movements = sorted(f.movement for f in traversal.values())
        self.assertEqual(movements, ["burrow", "fly", "walk", "walk", "walk"])
        self.assertEqual(sum(1 for f in traversal.values() if f.speed_bonus > 0), 1)

    def test_dragonborn_get_one_form_per_element(self):
        forms = filter_attack_forms(species=["Dragonborn"])
        dragon = {f.element: f for f in forms.values() if f.can_equip == ["Dragonborn"]}
        self.assertEqual(set(dragon), set(KNOWABLE_ELEMENTS))
        for form in dragon.values():
            self.assertEqual((form.range, form.innate_for), (10, ["Dragonborn"]))
            self.assertGreater(form.melee_damage_multiplier, 1)
        self.assertEqual(filter_attack_forms(element="FIRE"), {f.name: f for f in dragon.values() if f.element == "FIRE"})

    def test_nobody_else_can_learn_species_forms(self):
        for species in WEAPON_USERS:
            self.assertFalse(any(f.element or f.innate_for
                                 for f in available_forms("weapons", species).values()))

    def test_innate_forms_are_not_offered_to_learn(self):
        self.assertNotIn("MAGIC BLASTER", available_forms("origin", "Origin"))

    def test_loader_reads_subfolders_and_names_a_bad_file_by_its_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "deep"
            folder.mkdir()
            (folder / "a.json").write_text(json.dumps({"name": "A", "description": "d"}), encoding="utf-8")
            attack, origin = A.load_form_pools(Path(tmp))
            self.assertEqual(list(attack), ["A"])
            for bad in ({"name": "B", "description": "d", "type": "TRAVERSAL", "movement": "teleport"},
                        {"name": "B", "description": "d", "type": "TRAVERSAL", "affinities": {"FIRE": "loves"}},
                        {"name": "B", "description": "d", "element": "LAVA"},
                        {"name": "B", "description": "d", "wings": True}):
                (folder / "b.json").write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError) as caught:
                    A.load_form_pools(Path(tmp))
                self.assertTrue(str(caught.exception).startswith("deep/b.json:"), caught.exception)

    def test_new_fields_round_trip_and_old_pickles_fill_them_in(self):
        form = OriginForm("Zoom", "TRAVERSAL", "d", speed_bonus=2, movement="fly", affinities={"FIRE": "weak"})
        again = A.form_from_dict(dict(form))
        self.assertEqual(dict(again), dict(form))
        old = OriginForm.__new__(OriginForm)
        old.__setstate__({"name": "Old", "description": "d", "type": "TRAVERSAL", "range": 1, "bonus": 0,
                          "damage_multiplier": 1, "heal_multiplier": 1, "cost": 1})
        self.assertEqual((old.speed_bonus, old.movement, old.affinities, old.element, old.innate_for),
                         (0, "walk", {}, None, []))
        briefly = AttackForm.__new__(AttackForm)
        briefly.__setstate__({"name": "B", "description": "d", "cost": 1, "can_equip": ["Origin"], "innate": True})
        self.assertEqual((briefly.innate_for, hasattr(briefly, "innate")), (["Origin"], False))


class InnateForms(unittest.TestCase):
    def test_a_new_dragonborn_or_origin_has_them(self):
        dragon = make(DemonCharacter, "D", species="Dragonborn", known_forms=[])
        origin = make(DemonCharacter, "O", species="Origin", known_forms=[])
        self.assertEqual({f.element for f in dragon.attack_forms}, set(KNOWABLE_ELEMENTS))
        self.assertEqual([f.name for f in origin.attack_forms], ["MAGIC BLASTER"])

    def test_they_cannot_be_forgotten(self):
        origin = make(DemonCharacter, "O", species="Origin", known_forms=[])
        with self.assertRaises(ValueError):
            origin.forget_form("MAGIC BLASTER")

    def test_an_old_save_gets_them(self):
        origin = make(DemonCharacter, "O", species="Origin", known_forms=[])
        state = dict(origin.__dict__)
        state["known_forms"] = []
        old = DemonCharacter.__new__(DemonCharacter)
        old.__setstate__(state)
        self.assertEqual([f.name for f in old.known_forms], ["MAGIC BLASTER", "Bare Hands"])

    def test_no_duplicates_through_json_or_pickle(self):
        dragon = make(DemonCharacter, "D", species="Dragonborn", known_forms=[])
        self.assertEqual(len(character_from_dict(dragon.to_dict()).known_forms), 10)  # nine and Bare Hands
        self.assertEqual(len(pickle.loads(pickle.dumps(dragon)).known_forms), 10)

    def test_puppeteers_learn_weapons(self):
        pup = make(DemonCharacter, "P", species="Puppeteer", known_forms=[])
        with _weapons("Test Club", "Test Bow"):
            pup.learn_form("Test Club")
            pup.learn_form("Test Bow")
        self.assertEqual([f.name for f in pup.known_forms], ["Test Club", "Test Bow"])

    def test_a_necrowitch_is_held_to_its_cap(self):
        witch = make(DemonCharacter, "N", species="Necrowitch", secondary_species="Human", strength=25, known_forms=[])
        with _weapons("Test Club", "Test Bow"):
            witch.learn_form("Test Club")
            with self.assertRaises(ValueError):
                witch.learn_form("Test Bow")


def _dragon(cls=DemonCharacter, name="Dragon", **kw):
    return make(cls, name, species="Dragonborn", known_forms=[], **kw)


def _form(character, element):
    return next(f for f in character.attack_forms if f.element == element)


class Dragonborn(unittest.TestCase):
    def setUp(self):
        use_dice(self)

    def test_an_element_form_costs_no_ap_and_hits_with_its_element(self):
        dragon, orc = _dragon(), make(DemonEnemy, "Orc")
        battle = strategy([dragon], [orc], first=dragon)
        ap = dragon.action_points
        result = run(battle.attack(dragon, orc, _form(dragon, "FIRE")))
        turn_end = dragon.technique // 2  # the attack ends its turn, which gives half its Technique
        self.assertEqual((dragon.action_points, result.element), (ap + turn_end, "FIRE"))
        self.assertIn("FIRE", orc.discovered_elements)

    def test_it_cannot_be_imbued_with_another_element(self):
        dragon, orc = _dragon(), make(DemonEnemy, "Orc")
        battle = strategy([dragon], [orc], first=dragon)
        self.assertEqual(battle.attack_refusal(dragon, orc, _form(dragon, "FIRE"), "ICE"), "form_has_element")

    def test_affinities_change_only_when_the_turn_ends_to_the_last_element_used(self):
        dragon, orc = _dragon(attack_limit=2), make(DemonEnemy, "Orc")
        battle = strategy([dragon], [orc], first=dragon)
        run(battle.attack(dragon, orc, _form(dragon, "ICE")))
        self.assertEqual(dragon.affinity_to("FIRE"), "normal")  # mid-turn: nothing yet
        run(battle.attack(dragon, orc, _form(dragon, "FIRE")))   # the second attack ends the turn
        self.assertIs(battle.current.character, orc)
        self.assertEqual(dragon.affinity_to("WATER"), ELEMENT_CHART["FIRE"]["WATER"])

    def test_a_turn_with_no_element_keeps_the_last_ones(self):
        dragon, orc = _dragon(), make(DemonEnemy, "Orc")
        battle = strategy([dragon], [orc], first=dragon)
        run(battle.attack(dragon, orc, _form(dragon, "FIRE")))
        battle.pass_turn(orc)
        battle.pass_turn(dragon)
        self.assertEqual(dragon.active_element, "FIRE")

    def test_an_action_with_an_element_counts_too(self):
        breath = Action("Breath", "d", 1, available_elements=["DARK"])
        dragon, orc = _dragon(actions=[breath]), make(DemonEnemy, "Orc")
        battle = strategy([dragon], [orc], first=dragon)
        run(battle.use_action(dragon, [orc], breath, element="DARK"))
        self.assertEqual(dragon.active_element, "DARK")

    def test_more_damage_up_close(self):
        for distance, expected in ((1, 21), (3, 14)):
            dragon, orc = _dragon(), make(DemonEnemy, "Orc", health=100)
            battle = tactics([dragon], [orc], {dragon: (0, 0), orc: (0, distance)}, first=dragon, cols=8)
            run(battle.attack(dragon, orc, _form(dragon, "PSYCHIC")))
            self.assertEqual(100 - orc.health, expected, distance)

    def test_no_close_range_bonus_in_strategy(self):
        dragon, orc = _dragon(), make(DemonEnemy, "Orc", health=100)
        battle = strategy([dragon], [orc], first=dragon)
        run(battle.attack(dragon, orc, _form(dragon, "PSYCHIC")))
        self.assertEqual(orc.health, 86)


def _origin(cls=DemonCharacter, name="Origin", forms=(), current=None, **kw):
    return make(cls, name, species="Origin", known_forms=list(forms), traversal_form=current, **kw)


RUNNER = OriginForm("Runner", "TRAVERSAL", "d", speed_bonus=3, affinities={"FIRE": "weak"})
FLYER = OriginForm("Flyer", "TRAVERSAL", "d", movement="fly", affinities={"GROUND": "immune"})
DIGGER = OriginForm("Digger", "TRAVERSAL", "d", movement="burrow")


class OriginAffinities(unittest.TestCase):
    def test_it_starts_with_the_form_it_is_in(self):
        origin = _origin(forms=[RUNNER], current="Runner")
        strategy([origin], [make(DemonEnemy, "Orc")])
        self.assertEqual(origin.affinity_to("FIRE"), "weak")

    def test_switching_counts_once_the_turn_ends(self):
        origin = _origin(forms=[RUNNER, FLYER], current="Runner", element_affinities={"ICE": "resist"})
        orc = make(DemonEnemy, "Orc")
        battle = strategy([origin], [orc], first=origin)
        battle.switch_traversal_form(origin, "Flyer")
        self.assertEqual(origin.affinity_to("FIRE"), "weak")       # still the Runner's
        battle.pass_turn(origin)
        self.assertEqual(origin.affinity_to("FIRE"), "normal")     # now the Flyer's
        self.assertEqual(origin.affinity_to("GROUND"), "immune")

    def test_in_no_form_it_has_its_own(self):
        origin = _origin(forms=[RUNNER], current="Runner", element_affinities={"ICE": "resist"})
        orc = make(DemonEnemy, "Orc")
        battle = strategy([origin], [orc], first=origin)
        battle.switch_traversal_form(origin, None)
        battle.pass_turn(origin)
        self.assertEqual((origin.affinity_to("FIRE"), origin.affinity_to("ICE")), ("normal", "resist"))

    def test_outside_battle_it_has_its_own(self):
        origin = _origin(forms=[RUNNER], current="Runner")
        self.assertEqual(origin.affinity_to("FIRE"), "normal")

    def test_it_can_attack_in_a_traversal_form_with_ap_to_imbue(self):
        use_dice(self)
        origin = _origin(forms=[RUNNER], current="Runner", known_elements=["FIRE"])
        orc = make(DemonEnemy, "Orc")
        battle = tactics([origin], [orc], {origin: (0, 0), orc: (0, 9)}, first=origin, cols=10)
        blast = next(f for f in origin.attack_forms if f.name == "MAGIC BLASTER")
        ap = origin.action_points
        self.assertTrue(run(battle.attack(origin, orc, blast, element="FIRE")).success)
        self.assertEqual(origin.action_points, ap - 3 + origin.technique // 2)  # + the turn's end


class OriginMovement(unittest.TestCase):
    def scene(self, form, terrain=None, origin_at=(0, 0), orc_at=(5, 5), **kw):
        self.origin = _origin(forms=[RUNNER, FLYER, DIGGER], current=form, speed=4)
        self.orc = make(DemonEnemy, "Orc")
        return tactics([self.origin], [self.orc], {self.origin: origin_at, self.orc: orc_at},
                       first=self.origin, terrain=terrain, **kw)

    def test_a_runner_has_more_speed(self):
        battle = self.scene("Runner")
        self.assertEqual(battle.movement_remaining(self.origin), 7)
        self.assertTrue(battle.move(self.origin, (5, 0)).success)  # 5 tiles: too far on foot alone

    def test_switching_mid_turn_changes_what_is_left(self):
        battle = self.scene(None)
        battle.move(self.origin, (0, 3))
        self.assertEqual(battle.movement_remaining(self.origin), 1)
        battle.switch_traversal_form(self.origin, "Runner")
        self.assertEqual(battle.movement_remaining(self.origin), 4)

    def test_a_flyer_ignores_difficult_and_dangerous_tiles(self):
        terrain = {(0, c): DANGEROUS for c in (1, 2)} | {(1, c): DIFFICULT for c in range(6)}
        terrain |= {(r, c): DANGEROUS for r in range(2, 6) for c in range(6) if (r, c) != (5, 5)}
        battle = self.scene("Flyer", terrain)
        self.assertEqual(battle.routes((0, 0), self.origin)[(0, 3)].cost, 3)
        battle.move(self.origin, (0, 3))
        self.assertEqual(self.origin.health, 60)

    def test_a_flyer_crosses_void_but_cannot_stop_on_it(self):
        wall = {(r, 1): VOID for r in range(6)}
        battle = self.scene("Flyer", wall)
        routes = battle.routes((0, 0), self.origin)
        self.assertNotIn((0, 1), routes)
        self.assertEqual(routes[(0, 2)].cost, 2)
        self.assertTrue(battle.move(self.origin, (0, 2)).success)

    def test_walking_cannot_cross_that_void(self):
        battle = self.scene(None, {(r, 1): VOID for r in range(6)})
        self.assertEqual(battle.move(self.origin, (0, 2)).reason, "no_path")

    def test_a_digger_passes_under_people_and_hazards_but_not_void(self):
        ally = foe("Ally")
        origin = _origin(forms=[DIGGER], current="Digger", speed=4)
        orc = make(DemonEnemy, "Orc")
        battle = tactics([origin, ally], [orc], {origin: (0, 0), ally: (0, 1), orc: (1, 1)}, first=origin,
                         rows=2, cols=4, terrain={(0, 2): DANGEROUS, (1, 2): DANGEROUS})
        route = battle.routes((0, 0), origin)[(0, 3)]
        self.assertEqual(route.cost, 3)
        battle.move(origin, (0, 3))
        self.assertEqual((origin.health, battle.position_of(origin)), (60, (0, 3)))
        self.assertNotIn((0, 1), battle.routes((0, 3), origin))  # still can't stop on someone
        battle2 = self.scene("Digger", {(r, 1): VOID for r in range(6)})
        self.assertEqual(battle2.move(self.origin, (0, 2)).reason, "no_path")

    def test_a_flyer_pushed_onto_a_hazard_is_unhurt(self):
        use_dice(self)
        shove = Action("Shove", "d", 1, available_elements=["DARK"], target_move=(1, "forward"), damage_multiplier=0.0)
        pusher = make(DemonEnemy, "Pusher", actions=[shove])
        origin = _origin(forms=[FLYER], current="Flyer")
        battle = tactics([origin], [pusher], {pusher: (0, 0), origin: (1, 0)}, first=pusher,
                         terrain={(2, 0): DANGEROUS}, facing={pusher: "down"})
        run(battle.use_action(pusher, [origin], shove))
        self.assertEqual((battle.position_of(origin), origin.health), ((2, 0), 60))


class CPUAndForms(unittest.TestCase):
    def test_a_dragonborn_cpu_never_tries_to_imbue_its_forms(self):
        cpu = _dragon(CPUEnemy, "Cpu", level=3)
        battle = strategy([foe("A")], [cpu], first=cpu)
        attacks = [o for o in choices(battle, cpu) if o.kind == "attack"]
        self.assertTrue(attacks)
        self.assertTrue(all(o.element is None and o.form.element for o in attacks))

    def test_a_dragonborn_cpu_goes_for_a_seen_weakness_with_the_right_form(self):
        cpu = _dragon(CPUEnemy, "Cpu", level=3)
        hero = foe("A", element_affinities={"ICE": "weak"})
        battle = strategy([hero], [cpu], first=cpu)
        for element in KNOWABLE_ELEMENTS:
            battle.knowledge.saw_element(hero, element, by=cpu)
        picked = [o.form.element for o in choices(battle, cpu)]
        self.assertGreater(picked.count("ICE"), len(picked) * 0.8)

    def test_level_2_switches_to_the_runner_to_reach_someone(self):
        # 13 tiles away: out of even the Origin attack's range 10, and 2 speed won't fix that; 5 will.
        cpu = make(CPUEnemy, "Cpu", species="Origin", known_forms=[RUNNER], speed=2, level=2)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 13)}, cols=14)
        self.assertEqual({o.kind for o in choices(battle, cpu)}, {"switch"})

    def test_level_1_does_not_think_about_it(self):
        cpu = make(CPUEnemy, "Cpu", species="Origin", known_forms=[RUNNER], speed=2, level=1)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 13)}, cols=14)
        self.assertGreater(len({o.kind for o in choices(battle, cpu, seeds=60)}), 1)

    def test_level_4_picks_the_form_that_takes_what_it_has_been_hit_with(self):
        resists = OriginForm("Shell", "TRAVERSAL", "d", affinities={"FIRE": "resist"})
        weak = OriginForm("Paper", "TRAVERSAL", "d", affinities={"FIRE": "weak"})
        for level, expect_switch in ((4, True), (3, False)):
            cpu = make(CPUEnemy, "Cpu", species="Origin", known_forms=[resists, weak], traversal_form="Paper",
                       level=level)
            hero = foe("Hero")
            battle = strategy([hero], [cpu], first=cpu)
            battle.knowledge.saw_element(cpu, "FIRE", by=hero)
            switched = [o for o in choices(battle, cpu) if o.kind == "switch"]
            self.assertEqual(bool(switched) and all(o.traversal == "Shell" for o in switched), expect_switch, level)

    def test_whole_battles_with_dragonborn_and_origins_finish(self):
        def team(cls, level, prefix):
            return [
                make(cls, prefix + " Dragon", species="Dragonborn", known_forms=[], level=level, speed=4),
                make(cls, prefix + " Origin", species="Origin", level=level, speed=3, known_elements=["FIRE"],
                     known_forms=[RUNNER, FLYER, DIGGER], traversal_form="Runner"),
                make(cls, prefix + " Pup", species="Puppeteer", level=level, known_forms=[slash()],
                     control_cost=4, puppet_difficulty=12),
            ]

        async def play(a, b, seed):
            random.seed(seed)
            allies, enemies = team(CPUAlly, a, "A"), team(CPUEnemy, b, "B")
            grid = Grid(rows=6, cols=8, default=SquareType.DEFAULT)
            for r in range(1, 5):
                grid.set(r, 4, VOID)
            grid.set(2, 2, DANGEROUS)
            battle = Battle(BattleType.TACTICS, allies, enemies, grid=grid)
            for row, character in enumerate(allies):
                battle.place(character, (row, 0), facing="right")
            for row, character in enumerate(enemies):
                battle.place(character, (row, 7), facing="left")
            await battle.start()
            for _ in range(1500):
                if battle.is_over():
                    return battle
                await battle.take_ai_turn()
            return battle

        for a, b in ((1, 1), (2, 5), (4, 4), (8, 10), (10, 3)):
            with self.subTest(a=a, b=b):
                self.assertTrue(asyncio.run(play(a, b, a * 10 + b)).is_over())


if __name__ == "__main__":
    unittest.main()
