"""Falling to 0 health: a party member is knocked out (a death gauge of half its max health, healed back
up by anything, finished off when the gauge runs out) or, in a battle where the fallen leave, leaves
until it's over; an enemy explodes (or leaves, if it's set to be knocked out). Whoever dies explodes:
a sphere twice its volume, damaging its own side and healing the other by half its max health times
the d100 of the hit that finished it. The dead stay dead after a real battle."""
import pickle
import unittest

from tests.support import _begun, choices, make, run, slash, strategy, tactics, use_dice
import core.store as store
from core.battle import Battle
from core.models import Action, CPUAlly, CPUEnemy, DemonAlly, DemonCharacter, DemonEnemy, character_from_dict


def big(**kw):
    """A form that hits for exactly `damage` (at Strength 1 and a d100 of 100)."""
    return slash(name="Big", damage_multiplier=kw.pop("damage"), **kw)


class KnockedOut(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)
        self.hero = make(DemonCharacter, "Hero", health=60)
        self.medic = make(DemonAlly, "Medic", support=10, known_forms=[slash(name="Mend", damage_multiplier=0)])
        self.orc = make(DemonEnemy, "Orc", health=500, strength=1, known_forms=[big(damage=60)])

    def knock_out_hero(self, battle):
        run(battle.attack(self.orc, self.hero, self.orc.known_forms[0]))

    def test_a_party_member_is_knocked_out_with_half_its_max_health_as_a_death_gauge(self):
        battle = strategy([self.hero, self.medic], [self.orc], first=self.orc)
        self.knock_out_hero(battle)
        self.assertEqual((battle.standing_of(self.hero), battle.death_gauge_of(self.hero)), ("knocked_out", 30))
        self.assertTrue(battle.in_fight(self.hero))  # it can still be targeted
        self.assertFalse(battle.is_over())

    def test_it_stays_on_the_map_and_its_turn_is_skipped(self):
        battle = tactics([self.hero, self.medic], [self.orc], {self.hero: (0, 0), self.medic: (3, 3), self.orc: (0, 1)},
                         first=self.orc)
        self.knock_out_hero(battle)
        self.assertEqual(battle.position_of(self.hero), (0, 0))
        for _ in range(4):
            self.assertIsNot(battle.current.character, self.hero)
            battle.pass_turn(battle.current.character)

    def test_damage_comes_off_the_death_gauge_and_at_zero_it_dies(self):
        self.orc.known_forms = [big(damage=20)]
        battle = strategy([self.hero, self.medic], [self.orc], first=self.orc)
        object.__setattr__(self.hero, "health", 1)
        run(battle.attack(self.orc, self.hero, self.orc.known_forms[0]))  # 1 -> knocked out, gauge 30
        battle.turn_index = battle.turn_order.index(battle._combatant_for(self.orc))
        object.__setattr__(self.orc, "attacks_remaining", 5)
        run(battle.attack(self.orc, self.hero, self.orc.known_forms[0]))
        self.assertEqual(battle.death_gauge_of(self.hero), 10)
        run(battle.attack(self.orc, self.hero, self.orc.known_forms[0]))
        self.assertEqual(battle.standing_of(self.hero), "dead")
        self.assertFalse(battle.in_fight(self.hero))
        self.assertEqual(battle.attack_refusal(self.orc, self.hero, self.orc.known_forms[0]), "not_in_battle")

    def test_any_healing_gets_it_back_up_from_zero_and_the_gauge_never_refills(self):
        self.orc.known_forms = [big(damage=70)]
        battle = strategy([self.hero, self.medic], [self.orc], first=self.orc)
        self.knock_out_hero(battle)                      # gauge 30
        battle._change_health(self.hero, -12)            # gauge 18
        battle._change_health(self.hero, 25)             # back up, from 0
        self.assertEqual((battle.standing_of(self.hero), self.hero.health), ("up", 25))
        battle._change_health(self.hero, -40)            # down again: the gauge is where it was
        self.assertEqual((battle.standing_of(self.hero), battle.death_gauge_of(self.hero)), ("knocked_out", 18))

    def test_a_knocked_out_character_cannot_counter(self):
        battle = strategy([self.hero, self.medic], [self.orc], first=self.orc)
        self.knock_out_hero(battle)
        battle.turn_index = battle.turn_order.index(battle._combatant_for(self.orc))
        object.__setattr__(self.orc, "attacks_remaining", 5)
        use_dice(self, d20=-20)  # a natural 1: a miss, which would give a counter
        result = run(battle.attack(self.orc, self.hero, self.orc.known_forms[0]))
        self.assertIsNone(result.counter)

    def test_the_battle_is_lost_when_the_whole_party_is_down(self):
        battle = strategy([self.hero], [self.orc], first=self.orc)
        self.knock_out_hero(battle)
        self.assertEqual(battle.winner(), "enemies")


class FallenLeave(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)
        self.hero = make(DemonCharacter, "Hero", health=60)
        self.friend = make(DemonAlly, "Friend")
        self.orc = make(DemonEnemy, "Orc", health=500, strength=1, known_forms=[big(damage=60)])

    def test_they_leave_the_map_and_come_back_at_full_health_after_a_real_battle(self):
        battle = Battle(BattleType.TACTICS, [self.hero, self.friend], [self.orc], grid=grid(), fallen_leave=True)
        for c, spot in ((self.hero, (0, 0)), (self.friend, (3, 3)), (self.orc, (0, 1))):
            battle.place(c, spot)
        _begun(battle, self.orc)
        run(battle.attack(self.orc, self.hero, self.orc.known_forms[0]))
        self.assertEqual((battle.standing_of(self.hero), battle.position_of(self.hero)), ("out", None))
        self.assertFalse(battle.in_fight(self.hero))
        battle.aftermath()
        self.assertEqual(self.hero.health, 60)


class Enemies(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)
        self.hero = make(DemonCharacter, "Hero", strength=1, known_forms=[big(damage=100)])
        self.friend = make(DemonAlly, "Friend", health=100)
        self.imp = make(DemonEnemy, "Imp", health=40)
        self.other = make(DemonEnemy, "Other", health=100)

    def test_an_enemy_explodes_by_default(self):
        self.assertEqual(self.imp.on_defeat, "explode")
        battle = tactics([self.hero, self.friend], [self.imp, self.other],
                         {self.hero: (2, 2), self.friend: (3, 3), self.imp: (2, 3), self.other: (1, 3)}, first=self.hero)
        object.__setattr__(self.other, "health", 50)
        object.__setattr__(self.hero, "health", 30)
        object.__setattr__(self.friend, "health", 50)
        run(battle.attack(self.hero, self.imp, self.hero.known_forms[0]))
        self.assertEqual((battle.standing_of(self.imp), battle.position_of(self.imp)), ("dead", None))
        # Half of 40 × a d100 of 100% = 20: its teammate takes it, the hero and the friend are healed by it.
        self.assertEqual((self.hero.health, self.friend.health, self.other.health), (50, 70, 30))

    def test_the_log_puts_the_hit_before_what_it_caused(self):
        battle = strategy([self.hero], [self.imp, self.other], first=self.hero)
        mark = len(battle.log)
        run(battle.attack(self.hero, self.imp, self.hero.known_forms[0]))
        lines = battle.log[mark:]
        self.assertIn("hits Imp", lines[0])
        self.assertTrue(any("Imp dies" in line for line in lines[1:]))

    def test_the_explosion_is_sized_by_the_finishing_hits_d100(self):
        use_dice(self, d20=15, d100=60)  # a d100 of 60: 100 × 0.6 = 60 damage, still enough
        battle = strategy([self.hero], [self.imp, self.other], first=self.hero)
        object.__setattr__(self.hero, "health", 30)
        run(battle.attack(self.hero, self.imp, self.hero.known_forms[0]))
        self.assertEqual((self.hero.health, self.other.health), (30 + 12, 100 - 12))  # 20 × 0.6

    def test_set_to_be_knocked_out_it_leaves_without_exploding(self):
        self.imp.on_defeat = "knock_out"
        battle = tactics([self.hero, self.friend], [self.imp, self.other],
                         {self.hero: (2, 2), self.friend: (3, 3), self.imp: (2, 3), self.other: (5, 5)}, first=self.hero)
        run(battle.attack(self.hero, self.imp, self.hero.known_forms[0]))
        self.assertEqual((battle.standing_of(self.imp), battle.position_of(self.imp)), ("out", None))
        self.assertEqual((self.hero.health, self.friend.health), (60, 100))
        with self.assertRaises(ValueError):
            self.imp.on_defeat = "melt"

    def test_the_blast_is_a_sphere_twice_its_volume(self):
        self.assertAlmostEqual(Battle.blast_radius((1, 1, 1)), 0.7816, places=3)
        battle = tactics([self.hero, self.friend], [self.imp, self.other],
                         {self.imp: (2, 2), self.hero: (3, 3), self.friend: (2, 4), self.other: (5, 5)}, first=self.hero)
        caught = battle.blast_targets(self.imp, battle.body_of(self.imp))
        self.assertEqual(caught, [self.hero])  # the diagonal neighbour is in, two tiles away isn't

    def test_with_no_map_it_catches_everyone(self):
        battle = strategy([self.hero, self.friend], [self.imp, self.other], first=self.hero)
        self.assertEqual(set(battle.blast_targets(self.imp, None)), {self.hero, self.friend, self.other})

    def test_a_dying_party_member_explodes_too(self):
        battle = strategy([self.hero, self.friend], [self.imp, self.other], first=self.hero)
        object.__setattr__(self.imp, "health", 10)
        battle._change_health(self.friend, -100)  # knocked out: gauge 50
        battle._change_health(self.friend, -50)   # dead: 50 (half of 100 × 100%) hurts the party, heals the enemies
        self.assertEqual(battle.standing_of(self.friend), "dead")
        self.assertEqual((self.hero.health, self.imp.health), (10, 40))

    def test_explosions_chain_through_the_dying_ones_teammates(self):
        battle = strategy([self.hero, self.friend], [self.imp, self.other], first=self.hero)
        object.__setattr__(self.friend, "health", 10)
        battle._change_health(self.other, -100)  # dies: 50 to the imp (40 health), +50 to the party
        # The imp dies of it and explodes in turn: +20 more for the party (the other is gone already).
        self.assertEqual((battle.standing_of(self.imp), self.friend.health), ("dead", 80))

    def test_an_enemy_blast_gets_a_knocked_out_party_member_back_up(self):
        battle = strategy([self.hero, self.friend], [self.imp, self.other], first=self.hero)
        battle._change_health(self.hero, -60)  # knocked out
        battle._change_health(self.imp, -40)   # dies: +20 to the party
        self.assertEqual((battle.standing_of(self.hero), self.hero.health), ("up", 20))

    def test_a_party_blast_eats_a_knocked_out_teammates_death_gauge(self):
        battle = strategy([self.hero, self.friend], [self.imp, self.other], first=self.hero)
        battle._change_health(self.hero, -60)    # knocked out: gauge 30
        battle._change_health(self.friend, -100)
        battle._change_health(self.friend, -50)  # dies: 50 to the hero's gauge, which runs out
        self.assertEqual(battle.standing_of(self.hero), "dead")


class OffTheMap(unittest.TestCase):
    """Whoever dies mid-move, or from the hit before its push, isn't moved any further."""

    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)

    def test_a_push_on_someone_the_hit_killed(self):
        shove = Action("Shove", "d", 1, available_elements=["GROUND"], damage_multiplier=10, target_move=(2, "forward"))
        hero = make(DemonCharacter, "Hero", actions=[shove])
        imp = make(DemonEnemy, "Imp", health=10)
        battle = tactics([hero], [imp], {hero: (2, 2), imp: (3, 2)}, first=hero)
        self.assertTrue(run(battle.use_action(hero, [imp], shove)).success)
        self.assertEqual((battle.standing_of(imp), battle.position_of(imp)), ("dead", None))

    def test_dying_on_dangerous_ground_mid_move(self):
        hero = make(DemonCharacter, "Hero")
        imp = make(DemonEnemy, "Imp")
        wall = {(1, col): SquareType.EMPTY for col in range(3)}  # so the way there is over the hazard
        battle = tactics([hero], [imp], {hero: (5, 5), imp: (0, 0)}, first=imp,
                         terrain={(0, 1): SquareType.DANGEROUS, **wall})
        object.__setattr__(imp, "health", 1)
        self.assertTrue(battle.move(imp, (0, 2)).success)
        self.assertEqual((battle.standing_of(imp), battle.position_of(imp)), ("dead", None))


class Death(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_the_dead_stay_dead_after_a_real_battle_and_cannot_fight(self):
        hero, orc = make(DemonCharacter, "Hero"), make(DemonEnemy, "Orc")
        battle = strategy([hero], [orc], first=orc)
        battle._change_health(hero, -60)
        battle._change_health(hero, -30)
        battle.aftermath()
        self.assertTrue(hero.dead)
        with self.assertRaisesRegex(ValueError, "dead"):
            Battle(BattleType.STRATEGY, [hero], [orc])

    def test_a_test_battle_never_saves_it(self):
        hero, orc = make(DemonCharacter, "Hero"), make(DemonEnemy, "Orc")
        battle = new_battle(BattleType.STRATEGY, [hero], [orc], test=True)
        run(battle.start())
        copy = battle.combatants[0].character
        battle._change_health(copy, -60)
        battle._change_health(copy, -30)
        self.assertFalse(hero.dead)  # a test battle's end never calls aftermath, and it's a copy anyway

    def test_saves_and_json(self):
        hero, orc = make(DemonCharacter, "Hero", dead=True), make(CPUEnemy, "Orc", on_defeat="knock_out")
        self.assertTrue(character_from_dict(hero.to_dict()).dead)
        self.assertEqual(character_from_dict(orc.to_dict()).on_defeat, "knock_out")
        old_hero, old_orc = DemonCharacter.__new__(DemonCharacter), CPUEnemy.__new__(CPUEnemy)
        for old, original in ((old_hero, hero), (old_orc, orc)):
            state = dict(original.__dict__)
            state.pop("dead"), state.pop("on_defeat", None)
            old.__setstate__(state)
        self.assertEqual((old_hero.dead, old_orc.on_defeat), (False, "explode"))
        self.assertTrue(pickle.loads(pickle.dumps(hero)).dead)

    def test_a_cpu_ally_fights_for_the_party_so_it_is_knocked_out(self):
        ally, orc = make(CPUAlly, "Ally"), make(DemonEnemy, "Orc")
        battle = strategy([ally], [orc], first=orc)
        battle._change_health(ally, -60)
        self.assertEqual(battle.standing_of(ally), "knocked_out")


class Cpu(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self)

    def test_it_heals_a_knocked_out_teammate_back_up(self):
        medic = make(CPUAlly, "Medic", level=8, support=20, known_forms=[slash(name="Mend", damage_multiplier=0.1)])
        hero = make(DemonCharacter, "Hero")
        orc = make(DemonEnemy, "Orc", health=500)
        battle = strategy([medic, hero], [orc], first=medic)
        battle._change_health(hero, -60)
        option = choices(battle, medic)[0]
        self.assertEqual((option.kind, option.target), ("attack", hero))

    def test_it_leaves_a_knocked_out_opponent_alone(self):
        cpu = make(CPUEnemy, "Cpu", level=8)
        hero, other = make(DemonCharacter, "Hero"), make(DemonCharacter, "Other")
        battle = strategy([hero, other], [cpu], first=cpu)
        battle._change_health(hero, -60)
        self.assertTrue(all(o.target is not hero for o in choices(battle, cpu)))


# (imported late: the names above read better without them up top)
from core.battle import BattleType  # noqa: E402
from core.battle_setup import new_battle  # noqa: E402
from core.grid import Grid, SquareType  # noqa: E402


def grid():
    return Grid(rows=6, cols=6, default=SquareType.DEFAULT)


if __name__ == "__main__":
    unittest.main()
