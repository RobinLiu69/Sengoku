"""引擎測試。執行：python -m unittest discover tests"""
import base64
import json
import os
import random
import re
import sys
import tempfile
import unittest
import unittest.mock
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sengoku_engine import catalog, docs, sandbox  # noqa: E402
from sengoku_engine.battle import Battle  # noqa: E402
from sengoku_engine.match import Match  # noqa: E402
from sengoku_engine.model import Army, City, RuleError, check_loadout, muster, unit_price  # noqa: E402
from sengoku_engine.sandbox import MAX_CRASHES, LoadError, LocalPlayer, PlayerProcess  # noqa: E402
from sengoku_engine.war import capacity, enlist, find_players, play_war, run_wars, seats  # noqa: E402
from sengoku_engine.worldmap import MAPS, REGIONS, TRAITS, load_map, pick_homes, shortest_paths  # noqa: E402

RULES = catalog.RULES
SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "none", "soldiers": 100, "row": "front"}
RIDER = {"unit": "cavalry", "weapon": "bajo_yari", "armor": "domaru", "gear": "none", "soldiers": 100, "row": "front"}
BOW = {"unit": "archer", "weapon": "yumi", "armor": "none", "gear": "none", "soldiers": 100, "row": "rear"}
SIEGE = {"unit": "engineer", "weapon": "yari", "armor": "none", "gear": "hashigo", "soldiers": 600}
BOTS = os.path.join(ROOT, "bots")
EXAMPLE = os.path.join(ROOT, "examples", "my_strategy.py")


def one_army(*squads, **extra):
    return lambda info: {"armies": [dict({"squads": [dict(s) for s in squads]}, **extra)]}


def march_to(target):
    return lambda state: [{"type": "move", "army": a["id"], "to": target} for a in state["my_armies"]]


def ready(*players, homes=("gifu", "kofu", "hamamatsu", "ueda"), seed=1, **options):
    """在練習地圖建立比賽並完成開局編成，由測試自行逐日推進。players：各國的函式 dict。"""
    match = Match([LocalPlayer(p) for p in players], seed, "chubu", list(homes[:len(players)]), **options)
    for fid, player in match.players.items():
        if player.has("build"):
            muster(match.factions[fid], player.call("build", match.build_state(fid))[0])
    match.locate()
    return match


def place(match, army, city):
    army.city, army.road, army.destination = city, None, None
    match.locate()


class CatalogTest(unittest.TestCase):
    def test_items_reference_known_effects_and_classes(self):
        for table in (catalog.UNITS, catalog.WEAPONS, catalog.ARMORS, catalog.GEARS):
            for key, item in table.items():
                self.assertLessEqual(set(item["effects"]), set(catalog.EFFECTS), key)
                self.assertLessEqual(set(item.get("only", [])), {"foot", "mounted"}, key)
                self.assertLessEqual(set(item.get("classes", [])), set(catalog.WEAPON_CLASSES), key)
        for formation in catalog.FORMATIONS.values():
            self.assertLessEqual(set(formation["effects"]), set(catalog.FORMATION_EFFECTS))

    def test_every_item_is_usable_by_some_unit(self):
        def usable(weapon, armor="none", gear="none"):
            for unit in catalog.UNITS:
                try:
                    check_loadout(unit, weapon, armor, gear)
                    return True
                except RuleError:
                    pass
            return False
        self.assertTrue(all(usable(w) for w in catalog.WEAPONS))
        self.assertTrue(all(any(usable(w, a) for w in catalog.WEAPONS) for a in catalog.ARMORS))
        self.assertTrue(all(any(usable(w, "none", g) for w in catalog.WEAPONS) for g in catalog.GEARS))


class MapTest(unittest.TestCase):
    def test_maps_are_connected_and_valid(self):
        for mid in MAPS:
            world = load_map(mid)
            neighbors = {c: {} for c in world["cities"]}
            for a, b, length, _ in world["roads"]:
                self.assertNotIn(b, neighbors[a], (a, b))
                self.assertGreater(length, 0)
                neighbors[a][b] = neighbors[b][a] = length
            distance, step = shortest_paths(neighbors)
            for cid, city in world["cities"].items():
                self.assertEqual(len(distance[cid]), len(neighbors), cid)
                self.assertGreaterEqual(len(neighbors[cid]), 2 if mid == "japan" else 1, cid)
                self.assertIn(city["trait"], TRAITS)
                self.assertIn(city["terrain"], catalog.TERRAIN)
                self.assertIn(city["region"], REGIONS)
            start, goal = min(neighbors), max(neighbors)
            walked, here = 0, start
            while here != goal:
                walked, here = walked + neighbors[here][step[here][goal]], step[here][goal]
            self.assertEqual(walked, distance[start][goal])

    def test_homes_are_distinct_and_fair(self):
        world = load_map("japan")
        neighbors = {c: {} for c in world["cities"]}
        for a, b, length, _ in world["roads"]:
            neighbors[a][b] = neighbors[b][a] = length
        distance, _ = shortest_paths(neighbors)
        for count in (2, 24, capacity("japan")):
            homes = pick_homes(world, distance, count, random.Random(3))
            self.assertEqual(len(set(homes)), count)
            wealth = dict.fromkeys(homes, 0)
            for cid, city in world["cities"].items():
                wealth[min(homes, key=lambda h: (distance[cid][h], h))] += city["income"]
            if count == 24:
                self.assertGreater(min(wealth.values()), 0.55 * sum(wealth.values()) / count)
        self.assertGreaterEqual(capacity("japan"), 40)

    def test_seats_rotate_between_rounds(self):
        first, second = (seats(6, 2, turn, 1, "chubu") for turn in (0, 1))
        self.assertEqual((len(set(first)), len(set(second))), (6, 6))
        self.assertNotEqual(first, second)


class RulesTest(unittest.TestCase):
    def test_muster_respects_budget_and_rules(self):
        rich = dict(SPEAR, unit="hatamoto", armor="nanban", soldiers=60)
        bad = dict(SPEAR, unit="peasant", weapon="tanegashima")
        match = ready({"build": lambda i: {"armies": [{"squads": [bad, rich, dict(rich, gear="nobori")]}] * 60}}, {})
        faction = match.factions["F1"]
        self.assertGreaterEqual(faction.gold, 0)
        self.assertLessEqual(len(faction.armies), RULES["max_armies"])
        self.assertEqual(sum(a.value for a in faction.armies) + faction.gold, RULES["start_gold"])
        self.assertTrue(all(s.unit == "hatamoto" for a in faction.armies for s in a.squads))

    def test_soldiers_have_no_upper_limit(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=700), dict(SPEAR, soldiers=200))}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        self.assertEqual([s.soldiers for s in faction.armies[0].squads], [900])     # 相同裝備自動合併
        faction.gold, city.recruit_left = 10 ** 9, 10 ** 6
        match.apply_orders(faction, [{"type": "reinforce", "squad": "F1-1-1", "soldiers": 500000}])
        self.assertEqual((faction.errors, faction.soldiers), ([], 500900))

    def test_march_takes_ceil_days_and_captures_city(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=700)), "command": march_to("gujo")}, {})
        army = match.factions["F1"].armies[0]
        self.assertEqual((army.speed, match.distance["gifu"]["gujo"]), (3, 6))
        match.play_day()
        self.assertEqual((army.city, army.road["done"]), (None, 3))
        match.play_day()
        self.assertEqual(army.city, "gujo")
        match.play_day()
        self.assertEqual(match.cities["gujo"].owner, "F1")

    def test_own_cities_can_be_passed_without_stopping(self):
        match = ready({"build": one_army(RIDER)}, {})
        army = match.factions["F1"].armies[0]
        self.assertEqual([match.distance[a][b] for a, b in (("nagashima", "kiyosu"), ("kiyosu", "gifu"))], [3, 3])
        for owner, stop in (("F1", None), (None, "kiyosu")):
            match.cities["kiyosu"].owner = match.cities["nagashima"].owner = owner
            place(match, army, "nagashima")
            army.destination = "gifu"
            match.march(army)
            self.assertEqual(army.city, stop)

    def test_nation_falls_only_when_every_city_is_lost(self):
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(SPEAR)}, {"build": one_army(SPEAR)})
        match.cities["ueda"].owner = "F2"
        match.cities["kofu"].owner = "F1"                                   # 居城失守，但還有上田
        match.play_day()
        self.assertTrue(match.factions["F2"].alive)
        self.assertTrue(match.factions["F2"].armies)
        match.cities["ueda"].owner = "F1"
        match.play_day()
        fallen = match.factions["F2"]
        self.assertEqual((fallen.alive, fallen.armies, fallen.rank, fallen.fallen_day), (False, [], 3, 2))
        self.assertIsNone(match.result)
        match.cities["hamamatsu"].owner = "F1"
        match.play_day()
        self.assertEqual((match.result["winner"], match.result["unified"]), ("F1", True))
        self.assertEqual([f.rank for f in match.factions.values()], [1, 3, 2])

    def test_conquest_unifies_the_land(self):
        match = Match([LocalPlayer({"build": one_army(SIEGE), "command": march_to("kofu")}), LocalPlayer({})],
                      1, "chubu", ["gifu", "kofu"])
        result = match.play()
        self.assertEqual((result["winner"], result["unified"]), ("F1", True))
        self.assertLess(result["days"], 40)

    def test_day_limit_ranks_by_cities_then_army(self):
        match = ready({}, {"build": one_army(SPEAR)}, {}, max_days=2)
        match.cities["ueda"].owner = "F3"
        match.play_day()
        match.play_day()
        self.assertFalse(match.result["unified"])
        self.assertEqual([f.rank for f in match.factions.values()], [3, 2, 1])

    def test_capturing_a_city_loots_its_share_of_gold(self):
        match = ready({"build": one_army(SIEGE), "command": march_to("ueda")}, {}, homes=("fukashi", "kofu"))
        victim = match.factions["F2"]
        match.cities["ueda"].owner = "F2"
        victim.gold = 5001
        while match.cities["ueda"].owner == "F2":
            before = victim.gold
            match.play_day()
        event = next(e for e in match.day_events if e["type"] == "captured")
        self.assertEqual((event["faction"], event["from"], event["loot"]), ("F1", "F2", before // 2))

    def test_upkeep_and_desertion(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=900))}, {})
        faction = match.factions["F1"]
        due = round(9000 * RULES["upkeep"])
        self.assertEqual((match.upkeep(faction), faction.gold), (due, 1000))
        match.play_day()
        self.assertEqual((faction.gold, faction.soldiers), (1000 + RULES["home"]["income"] - due, 900))
        faction.gold = 0
        match.cities["gifu"].income = 0
        match.play_day()
        self.assertEqual((faction.gold, faction.soldiers), (0, 900 - round(900 * RULES["desertion"])))
        self.assertTrue(any(e["type"] == "unpaid" for e in faction.events))

    def test_no_battle_unless_someone_attacks(self):
        for choice, fights in (("hold", False), ("avoid", False), ("attack", True), ({"F1": "attack"}, True),
                               ({"all": "hold"}, False)):
            match = ready({"build": one_army(SPEAR), "engage": lambda s: "hold"},
                          {"build": one_army(SPEAR), "engage": lambda s, c=choice: c})
            for faction in match.factions.values():
                place(match, faction.armies[0], "suwa")
            match.play_day()
            self.assertEqual(bool(match.day_battles), fights, choice)

    def test_common_enemy_makes_two_nations_fight_side_by_side(self):
        big = dict(SPEAR, soldiers=300)
        match = ready({"build": one_army(big), "engage": lambda s: "attack"},
                      {"build": one_army(big), "engage": lambda s: {"F1": "attack", "all": "hold"}},
                      {"build": one_army(big), "engage": lambda s: {"F1": "attack", "all": "hold"}})
        for faction in match.factions.values():
            place(match, faction.armies[0], "suwa")
        match.play_day()
        self.assertEqual(len(match.day_battles), 1)
        battle = match.day_battles[0]
        self.assertEqual(sorted(battle["hostile"]), [["F1", "F2"], ["F1", "F3"]])
        self.assertEqual([battle["sides"][f]["result"] for f in ("F1", "F2", "F3")], ["lose", "win", "win"])

    def test_strongest_besieger_takes_the_city(self):
        hold = {"engage": lambda s: "hold"}
        match = ready({"build": one_army(dict(SPEAR, soldiers=500)), **hold}, {"build": one_army(SIEGE), **hold})
        for faction in match.factions.values():
            place(match, faction.armies[0], "suwa")
        match.cities["suwa"].defense = 10
        match.play_day()
        self.assertEqual(match.cities["suwa"].owner, "F2")

    def test_garrison_blocks_siege(self):
        hold = {"engage": lambda s: "hold"}
        match = ready({"build": one_army(SPEAR), **hold}, {"build": one_army(SIEGE), **hold})
        place(match, match.factions["F2"].armies[0], "gifu")
        match.play_day()
        self.assertEqual(match.cities["gifu"].defense, match.cities["gifu"].max_defense)
        self.assertEqual(match.income("F1"), 0)                             # 城內有他國部隊時沒有收入

    def test_armies_pass_each_other_on_roads(self):
        match = ready({"build": one_army(SPEAR), "command": march_to("gujo")},
                      {"build": one_army(SPEAR), "command": march_to("gifu")})
        for faction, a, b in ((match.factions["F1"], "gifu", "gujo"), (match.factions["F2"], "gujo", "gifu")):
            army = faction.armies[0]
            army.city, army.road = None, {"from": a, "to": b, "done": 2, "length": 6}
        match.play_day()
        self.assertFalse(match.day_battles)

    def test_fog_of_war(self):
        seen = []

        def watch(state):
            seen.append([(a["id"], a["faction"]) for a in state["enemy_armies"]])
            return []
        ninja = {"unit": "ninja", "weapon": "shuriken", "soldiers": 50}
        match = ready({"build": one_army(SPEAR), "command": watch},
                      {"build": lambda i: {"armies": [{"squads": [SPEAR]}, {"squads": [ninja]}]}})
        plain, stealth = match.factions["F2"].armies
        match.play_day()
        for spot in ("gujo", "suwa"):               # 岐阜的鄰城 → 視野外
            place(match, plain, spot)
            place(match, stealth, spot)
            match.play_day()
        self.assertEqual(seen, [[], [("F2-1", "F2")], []])

    def test_supply_and_starvation(self):
        match = ready({"build": one_army(SPEAR)}, {})
        army = match.factions["F1"].armies[0]
        place(match, army, "suwa")
        match.cities["suwa"].max_defense = match.cities["suwa"].defense = 10 ** 6
        for _ in range(RULES["base_food"] - 1):
            match.play_day()
        self.assertEqual((army.food, army.soldiers), (1, 100))
        match.play_day()
        self.assertEqual((army.food, army.soldiers), (0, 92))

    def test_recruiting_limits_and_discount(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=50))}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        gold, room = faction.gold, city.recruit_left
        match.apply_orders(faction, [
            {"type": "reinforce", "squad": "F1-1-1", "soldiers": 50},
            {"type": "raise", "city": "gifu", "squads": [dict(SPEAR, soldiers=99999)]},     # 自動減到徵兵上限
            {"type": "reinforce", "squad": "F1-1-1", "soldiers": 1},                        # 今日額度用完
            {"type": "raise", "city": "kiyosu", "squads": [SPEAR]}])                        # 不是我方城池
        self.assertEqual(faction.gold, gold - 10 * room)
        self.assertEqual((faction.soldiers, city.recruit_left), (50 + room, 0))
        self.assertEqual(len(faction.errors), 2)
        self.assertEqual(unit_price("cavalry", "yumi", "none", "none", "horse"),
                         (catalog.UNITS["cavalry"]["cost"] + 5) * 0.75)

    def test_transfer_merge_and_redirect(self):
        match = ready({"build": one_army(SPEAR, BOW)}, {})
        faction = match.factions["F1"]
        match.apply_orders(faction, [{"type": "transfer", "squad": "F1-1-2", "to": "new", "name": "弓隊"},
                                     {"type": "transfer", "squad": "F1-1-1", "to": "F1-2", "soldiers": 40}])
        self.assertEqual([[s.soldiers for s in a.squads] for a in faction.armies], [[60], [100, 40]])
        match.apply_orders(faction, [{"type": "merge", "army": "F1-2", "to": "F1-1"}])
        self.assertEqual([[s.soldiers for s in a.squads] for a in faction.armies], [[100, 100]])
        army = faction.armies[0]
        match.apply_orders(faction, [{"type": "move", "army": "F1-1", "to": "gujo"}])
        match.march(army)
        match.apply_orders(faction, [{"type": "move", "army": "F1-1", "to": "gifu"}])
        match.march(army)
        self.assertEqual(army.city, "gifu")
        self.assertEqual(faction.errors, [])


class BattleTest(unittest.TestCase):
    def fight(self, one, two, orders_one=None, orders_two=None, seed=0, owner=None, formation="gyorin"):
        armies = {}
        for fid, squads in (("F1", one), ("F2", two)):
            army = Army(f"{fid}-1", fid, fid, formation, "x")
            army.moved = True
            for spec in squads:
                army.add(dict(spec))
            armies[fid] = [army]
        city = City("x", dict(load_map("chubu")["cities"]["kiyosu"], terrain="plain"))
        city.owner = owner
        plans, notes = {"F1": orders_one, "F2": orders_two}, []
        battle = Battle(city, armies, {"F1": {"F2"}, "F2": {"F1"}}, "sunny", random.Random(seed),
                        lambda states: {f: plans[f](s) for f, s in states.items() if plans[f]},
                        lambda fid, text: notes.append(text))
        return battle.run(), armies, battle, notes

    def losses(self, fid, *args, **kwargs):
        rows = [self.fight(*args, seed=s, **kwargs)[0]["sides"][fid] for s in range(10)]
        return sum((r["before"] - r["after"]) / r["before"] for r in rows)

    def test_outcome_depends_on_ratio_not_scale(self):
        def scaled(k):
            return [dict(SPEAR, soldiers=100 * k), dict(BOW, soldiers=80 * k)], [dict(RIDER, soldiers=90 * k)]
        small, huge = (self.losses("F1", *scaled(k)) for k in (10, 1000))
        self.assertAlmostEqual(small, huge, delta=0.15 * huge)

    def test_splitting_a_squad_gives_no_advantage(self):
        whole = [dict(SPEAR, soldiers=1200)]
        parts = [dict(SPEAR, soldiers=300, gear=g) for g in ("none", "hyoro", "kusuribako", "hashigo")]     # 不影響戰鬥的配件
        foe = [dict(SPEAR, soldiers=1200)]
        kills = [sum(self.fight(mine, foe, seed=s)[0]["sides"]["F1"]["kills"] for s in range(12)) for mine in (whole, parts)]
        self.assertAlmostEqual(kills[1] / kills[0], 1, delta=0.12)

    def test_army_wide_effect_needs_enough_carriers(self):
        def aura(drummers):
            army = Army("F1-1", "F1", "x", "gyorin", "x")
            army.add(dict(SPEAR, soldiers=1000 - drummers))
            army.add(dict(SPEAR, soldiers=drummers, gear="jindaiko"))
            return army.aura("army_morale", 1.0)
        full = catalog.GEARS["jindaiko"]["effects"]["army_morale"]
        self.assertGreater(aura(10), 0.98)
        self.assertAlmostEqual(aura(125), (1 + full) / 2)
        self.assertAlmostEqual(aura(250), full)
        self.assertAlmostEqual(aura(600), full)

    def test_crowding_limits_attackers_per_target(self):
        _, _, battle, _ = self.fight([dict(SPEAR, soldiers=5000)], [SPEAR])
        battle.round = 2
        big, small = battle.fighters["F1"][0], battle.fighters["F2"][0]
        big.squad.soldiers, small.squad.soldiers, small.squad.morale = 5000, 100, 60
        big.status = small.status = "active"
        battle.refresh()
        big.do, big.target, big.aimed = "attack", small, True
        self.assertLessEqual(sum(b[3] for b in battle.allocate([big])), 100 * len(RULES["crowding"]))

    def test_guarding_spears_punish_charge(self):
        def charge(state):
            return {"all": "charge" if state["round"] == 1 else "guard"}
        guard = self.losses("F1", [RIDER], [SPEAR], charge, lambda s: {"all": "guard"})
        idle = self.losses("F1", [RIDER], [SPEAR], charge, lambda s: {"all": "attack" if s["round"] > 1 else "shift"})
        self.assertGreater(guard, idle)

    def test_infantry_cannot_strike_in_first_round(self):
        report, _, _, _ = self.fight([SPEAR], [SPEAR], lambda s: {"all": "attack"}, lambda s: {"all": "attack"})
        self.assertEqual(report["series"]["F1"][:2], [100, 100])
        self.assertLess(report["series"]["F1"][2], 100)

    def test_rear_is_protected_while_front_can_screen_it(self):
        for rear, covered in ((100, True), (250, True), (400, False)):
            seen = []
            self.fight([SPEAR], [SPEAR, dict(BOW, soldiers=rear)],
                       lambda s: seen.append(s["my_squads"][0]["targets"]) if s["round"] == 2 else None,
                       lambda s: {"all": "guard"})
            self.assertEqual("F2-1-2" not in seen[0], covered, rear)

    def test_retreat_gives_victory_to_other_side(self):
        report, armies, _, _ = self.fight([SPEAR], [SPEAR], lambda s: {"all": {"do": "retreat"}})
        self.assertEqual([report["sides"][f]["result"] for f in ("F1", "F2")], ["lose", "win"])
        self.assertGreater(armies["F1"][0].soldiers, 80)

    def test_walls_help_defender(self):
        def mirror(state):
            return {"all": "attack"}
        open_field = self.losses("F2", [SPEAR], [SPEAR], mirror, mirror)
        self.assertLess(self.losses("F2", [SPEAR], [SPEAR], mirror, mirror, owner="F2"), open_field)

    def test_invalid_orders_fall_back_to_default(self):
        _, _, _, notes = self.fight([BOW], [SPEAR], lambda s: {"F1-1-1": {"do": "charge"}, "Z": "attack"})
        self.assertTrue(any("近戰武器" in n for n in notes))
        self.assertTrue(any("沒有小隊" in n for n in notes))


class Chaos:
    """亂回傳各種垃圾的玩家，用來確認引擎不會當掉。"""
    JUNK = [None, True, -1, 0, 1e308, float("inf"), float("nan"), "", "attack", "F1-1", "F2-1-1", [], [[]], {}, {"do": []},
            "gifu", "front", 50, "ashigaru", "yari", {"type": "move"}, "new", "all", {"F1": "attack", "F2": []}]

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.name, self.author = "亂", ""

    def has(self, fn):
        return True

    def setup(self, static):
        self.places = list(static["cities"])
        json.dumps(static, allow_nan=False)

    def junk(self):
        return self.rng.choice(self.JUNK)

    def squad(self):
        rng = self.rng
        spec = {"unit": rng.choice(list(catalog.UNITS)), "weapon": rng.choice(list(catalog.WEAPONS)),
                "armor": rng.choice(list(catalog.ARMORS)), "gear": rng.choice(list(catalog.GEARS)),
                "soldiers": rng.randint(5, 400), "row": rng.choice(["front", "rear"])}
        if rng.random() < 0.15:
            spec[rng.choice(list(spec))] = self.junk()
        return spec

    def call(self, fn, state):
        rng = self.rng
        json.dumps(state, allow_nan=False)
        if rng.random() < 0.05:
            return self.junk(), None
        if fn == "build":
            return {"armies": [{"name": self.junk(), "formation": self.junk(),
                                "squads": [self.squad() for _ in range(6)]} for _ in range(6)]}, None
        if fn == "engage":
            pick = [*state["powers"], "all", "F99"]
            stance = ["attack", "hold", "avoid", self.junk()]
            return rng.choice([*stance, {rng.choice(pick): rng.choice(stance) for _ in range(3)}]), None
        if fn == "battle":
            ids = [s["id"] for s in state["my_squads"]] + ["all"]
            foes = [s["id"] for s in state["enemy_squads"]] + [self.junk()]
            return {i: {"do": rng.choice(list(catalog.ACTIONS) + [self.junk()]), "target": rng.choice(foes)}
                    for i in ids if rng.random() < 0.8}, None
        armies = [a["id"] for a in state["my_armies"]] + [self.junk()]
        squads = [s["id"] for a in state["my_armies"] for s in a["squads"]] + [self.junk()]
        orders = [self.junk() for _ in range(rng.randint(0, 2))]
        for _ in range(rng.randint(0, 14)):
            kind = rng.choice(["move", "move", "move", "formation", "row", "recruit", "reinforce", "raise", "equip",
                               "transfer", "merge", self.junk()])
            orders.append({
                "type": kind, "army": rng.choice(armies), "squad": self.squad() if kind == "recruit" else rng.choice(squads),
                "to": rng.choice(armies + ["new"]) if kind in ("transfer", "merge") else rng.choice(self.places[:8] + [self.junk()]),
                "formation": rng.choice(list(catalog.FORMATIONS) + [self.junk()]), "row": rng.choice(["front", "rear", self.junk()]),
                "soldiers": rng.choice([rng.randint(-5, 300), self.junk()]), "city": rng.choice(self.places[:5]),
                "squads": [self.squad()], "gear": rng.choice(list(catalog.GEARS)), "name": self.junk()})
        return orders, None


class RobustnessTest(unittest.TestCase):
    def test_garbage_input_never_breaks_the_match(self):
        battles = fallen = 0
        for seed in range(16):
            match = Match([Chaos(seed * 100 + i) for i in range(6)], seed, "chubu", max_days=70)
            base = match.record

            def record(match=match, base=base):
                owners = {c.owner for c in match.cities.values()}
                for faction in match.factions.values():
                    self.assertEqual(faction.alive, faction.id in owners or match.day == 0)
                    self.assertGreaterEqual(faction.gold, 0)
                    self.assertLessEqual(len(faction.armies), RULES["max_armies"])
                    for army in faction.armies:
                        self.assertTrue(1 <= len(army.squads) <= RULES["max_squads"])
                        self.assertNotEqual(army.city is None, army.road is None)
                        self.assertEqual(len({s.loadout for s in army.squads}) <= len(army.squads), True)
                        for squad in army.squads:
                            self.assertGreaterEqual(squad.soldiers, 1)
                            self.assertTrue(0 <= squad.morale <= squad.max_morale + 1e-6)
                for city in match.cities.values():
                    self.assertTrue(0 <= city.defense <= city.max_defense)
                    self.assertGreaterEqual(city.recruit_left, 0)
                base()
            match.record = record
            match.play()
            self.assertEqual(sorted(f.rank for f in match.factions.values()), [1, 2, 3, 4, 5, 6])
            json.dumps(match.replay(), allow_nan=False)
            battles += sum(len(f["battles"]) for f in match.frames)
            fallen += sum(not f.alive for f in match.factions.values())
        self.assertGreater(battles, 100)
        self.assertGreater(fallen, 0)


class WarTest(unittest.TestCase):
    """用真正的子行程打完整場比賽，檢查產出的檔案。"""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        broken = os.path.join(cls.folder.name, "broken.py")
        with open(broken, "w", encoding="utf-8") as file:
            file.write("import os")
        cls.entries, cls.failed = enlist([EXAMPLE, broken], find_players([BOTS]), 6, 1, progress=lambda *_: None)
        cls.standings, cls.wars = run_wars(cls.entries, cls.folder.name, 2, 5, "chubu", failed=cls.failed,
                                           progress=lambda *_: None)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def read(self, name):
        with open(os.path.join(self.folder.name, name), encoding="utf-8") as file:
            return file.read()

    def test_war_ends_in_unification_and_ranks_everyone(self):
        self.assertEqual((len(self.entries), len(self.failed)), (6, 1))
        for war in self.wars:
            self.assertTrue(war["unified"])
            self.assertEqual(sorted(r["rank"] for r in war["ranks"].values()), [1, 2, 3, 4, 5, 6])
        total = sum(r["points"] for r in self.standings)
        self.assertEqual(total, len(self.wars) * (sum(range(6)) + 3))

    def test_replay_page_contains_complete_data(self):
        page = self.read("war_1.html")
        self.assertNotIn("__DATA__", page)
        packed = re.search(r'<script id="data"[^>]*>([^<]+)</script>', page)[1]
        data = json.loads(zlib.decompress(base64.b64decode(packed)))
        self.assertEqual(len(data["frames"]), self.wars[0]["days"] + 1)
        self.assertEqual(len({f["color"] for f in data["factions"]}), 6)
        self.assertNotRegex(page, r'(src|href)="https?://')

    def test_reports_cover_every_section(self):
        for entry in self.entries:
            text = self.read(f"report_{entry['tag']}_1.md")
            for title in ("結果", "自動診斷", "國力走勢", "轉捩點", "關鍵數字", "重要會戰", "編成表現", "執行問題"):
                self.assertIn(f"## {title}", text)
        self.assertIn("broken.py", self.read("index.html"))

    def test_same_seed_reproduces_the_same_war(self):
        first, second = (play_war(self.entries, 9, "chubu", max_days=60)[0] for _ in range(2))
        self.assertEqual(json.dumps(first), json.dumps(second))

    def test_example_and_bots_run_without_program_errors(self):
        _, notes = play_war(self.entries, 3, "chubu")
        for entry, note in zip(self.entries, notes):
            self.assertFalse([n for n in note["issues"] if "執行失敗" in n or "編成" in n or "必須" in n or "不存在" in n], entry["tag"])


class SandboxTest(unittest.TestCase):
    BASE = "def build(info): return {'armies': []}\ndef command(state): return []\n"

    def player(self, code):
        file = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
        self.addCleanup(os.unlink, file.name)
        with file:
            file.write(code)
        player = PlayerProcess(file.name)
        self.addCleanup(player.close)
        return player

    def test_forbidden_code_is_rejected(self):
        for code in ("import os", "from subprocess import run", "open('x')", "x = ().__class__", "eval('1')",
                     "import dataclasses\ndataclasses.sys.exit()", "getattr((), '__cl' + 'ass__')",
                     "import random\nrandom._os.getcwd()", "from random import _os",
                     "import typing\ntyping.get_type_hints", "print(__builtins__)",
                     "def g(): yield\ng().gi_frame", "syntax error here"):
            with self.assertRaises(LoadError, msg=code):
                self.player(self.BASE + code)
        with self.assertRaises(LoadError):
            self.player("def build(info): return {}")       # 缺少 command

    def test_common_python_features_work(self):
        player = self.player(self.BASE + """
from __future__ import annotations
""".replace("from __future__ import annotations", "") + """
import math, random, collections, itertools, functools, heapq, json, copy, re, string, statistics, bisect
from collections import defaultdict, Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List

class Mode(Enum):
    A = 1

class Base:
    def __init__(self): self.x = 1

class Child(Base):
    def __init__(self):
        super().__init__()

@dataclass
class Plan:
    goal: Optional[str] = None
    seen: List[int] = field(default_factory=list)

count = 0
def engage(state):
    global count
    count += 1
    print('第', count, '次')
    plan = Plan('x', [count])
    ok = isinstance([], Iterable) and hasattr(plan, 'goal') and Child().x == 1 and Mode.A.value == 1
    return [ok, copy.deepcopy(plan).seen, math.ceil(1.2), Counter('aab')['a'], sorted({'b', 'a'}), (1, 2)]

if __name__ == '__main__':
    open('nothing')
""")
        self.assertEqual(player.call("engage", {}), ([True, [1], 2, 2, ["a", "b"], [1, 2]], None))
        self.assertEqual(player.call("engage", {})[0][1], [2])
        self.assertIn("第 2 次", "".join(player.printed))

    def test_errors_report_player_line_number(self):
        player = self.player(self.BASE + "def engage(state):\n    return state['nope']\n")
        result, error = player.call("engage", {})
        self.assertIsNone(result)
        self.assertIn("KeyError", error)
        self.assertIn("第 4 行", error)
        self.assertEqual(player.crashes, 0)
        self.assertIsNotNone(self.player(self.BASE + "def engage(s): return {1, 2}").call("engage", {})[1])

    def test_timeout_restarts_then_gives_up(self):
        player = self.player(self.BASE + "def engage(state):\n    while state: pass\n    return 'hold'\n")
        player.timeout = 0.3
        for _ in range(MAX_CRASHES - 1):
            self.assertIn("逾時", player.call("engage", {"x": 1})[1])
            self.assertEqual(player.call("engage", {})[0], "hold")
        player.call("engage", {"x": 1})
        self.assertFalse(player.has("engage"))


    def test_many_players_answer_in_order_even_if_one_hangs(self):
        code = self.BASE + "def engage(n):\n    while n['i'] == 2: pass\n    return n['i']\n"
        players = [self.player(code) for _ in range(6)]
        for player in players:
            player.timeout = 0.5
        jobs = [(p, "engage", lambda i=i: {"i": i}) for i, p in enumerate(players)]
        answers = sandbox.call_many(jobs, width=2)
        self.assertEqual([a[0] for a in answers], [0, 1, None, 3, 4, 5])
        self.assertIn("逾時", answers[2][1])

    ECHO = """
import copy

NAME = '測試'

def check(value):
    assert type(value) in (dict, list, str, int, float, bool, type(None)), type(value)
    for item in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()):
        check(item)

def build(info):
    check(info)
    return {'armies': [{'squads': [{'unit': 'ninja', 'weapon': 'shuriken', 'soldiers': 90},
                                   {'unit': 'engineer', 'weapon': 'yari', 'soldiers': 400}]} for _ in range(2)]}

def command(state):
    check(state)
    received = copy.deepcopy(state)
    for city in state['cities'].values():       # 玩家改動 state 不能影響隔天收到的內容
        city['owner'] = city['junk'] = 'changed'
    spots = list(state['cities'])
    return [{'type': 'move', 'army': a['id'], 'to': spots[state['day'] // 4 % 3 + i]}
            for i, a in enumerate(state['my_armies'])] + [received]
"""

    def test_compact_transfer_is_identical_to_plain_state(self):
        """獨立行程收到的是精簡格式，還原後必須和直接給的完整 state 一模一樣，包括行程重新啟動之後。"""
        def replies(player):
            """進行一場比賽，記下 player 每天的回傳（內含它收到的 state）。"""
            match = Match([player, LocalPlayer(module), LocalPlayer(module)], 4, "chubu", max_days=40)
            answers, collect = [], sandbox.call_many

            def record(jobs, *args):
                results = collect(jobs, *args)
                answers.extend(r for (p, fn, _), r in zip(jobs, results) if p is player and fn == "command")
                if len(answers) == 20 and isinstance(player, PlayerProcess):
                    player.close()
                return results
            with unittest.mock.patch("sengoku_engine.match.call_many", record):
                match.play()
            return answers
        module = {}
        exec(self.ECHO, module)
        remote, local = replies(self.player(self.ECHO)), replies(LocalPlayer(module))
        self.assertGreater(len(remote), 25)
        for day, (one, two) in enumerate(zip(remote, local), 1):
            self.assertIsNone(one[1], day)
            self.assertEqual(json.dumps(one[0]), json.dumps(two[0]), day)
        self.assertTrue(any(orders[-1]["enemy_armies"] for orders, _ in remote))
        self.assertEqual(len(remote), len(local))


class PortableSandboxTest(SandboxTest):
    """在不支援 fork 與 poll 的平台（Windows）使用的替代做法，行為必須相同。"""

    def setUp(self):
        for patch in (unittest.mock.patch.object(sandbox.Nursery, "supported", False),
                      unittest.mock.patch.object(sandbox, "Channel", sandbox.ThreadChannel)):
            patch.start()
            self.addCleanup(patch.stop)


class DocumentTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as file:
            self.readme = file.read()
        with open(os.path.join(ROOT, "examples", "sample_input.json"), encoding="utf-8") as file:
            self.sample = json.load(file)

    def test_readme_tables_are_in_sync(self):
        self.assertEqual(docs.render_readme(self.readme), self.readme, "請執行 python sengoku.py docs")

    def test_handwritten_numbers_match_engine(self):
        self.assertIn(f"累計 {MAX_CRASHES} 次", self.readme)
        self.assertIn(f"舊裝備 × {RULES['equip_refund']}", self.readme)
        from sengoku_engine import worker
        listed = re.search(r"可用模組：(.*)。", self.readme)[1]
        self.assertEqual(set(re.findall(r"`(\w+)`", listed)), set(worker.ALLOWED_MODULES) - {"__future__"})

    def test_documented_fields_match_sample(self):
        """實際送給玩家的欄位都有寫進 README。"""
        sample = self.sample
        fields = set()
        for name in ("build", "command", "engage", "battle"):
            fields |= set(sample[name])
        daily = sample["command"]
        fields |= set(daily["me"]) | set(next(iter(daily["cities"].values()))) | set(next(iter(daily["factions"].values())))
        fields |= set(daily["my_armies"][0]) | set(daily["my_armies"][0]["squads"][0]) | set(daily["enemy_armies"][0])
        fields |= set(sample["battle"]["my_squads"][0]) | set(sample["battle"]["enemy_squads"][0])
        for event in daily["events"]:
            fields |= set(event) | {event["type"]}
        for field in fields:
            self.assertRegex(self.readme, rf"[`\"]{field}[`\"]", field)

    def test_event_types_are_documented(self):
        with open(os.path.join(ROOT, "sengoku_engine", "match.py"), encoding="utf-8") as file:
            kinds = set(re.findall(r'self\.event\("(\w+)"', file.read()))
        for kind in kinds - {"end"}:
            self.assertIn(f"`{kind}`", self.readme, kind)

    def test_readme_order_examples_are_accepted(self):
        examples = re.findall(r'^\| `(\{"type".*?\})` \|', self.readme, re.M)
        self.assertEqual(len(examples), 9)
        for text in examples:
            order = text.replace('"squad": {...}', '"squad": ' + json.dumps(dict(SPEAR, soldiers=20)))
            order = json.loads(order.replace("[...]", json.dumps([dict(SPEAR, soldiers=20)])))
            match = ready({"build": lambda i: {"armies": [
                {"squads": [dict(SPEAR, soldiers=60, unit="samurai"), dict(BOW, soldiers=150)]}, {"squads": [SPEAR]}]}}, {})
            match.apply_orders(match.factions["F1"], [order])
            self.assertEqual(match.factions["F1"].errors, [], text)

    def test_readme_links_resolve(self):
        headings = {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in re.findall(r"^#+ (.+)$", self.readme, re.M)}
        for anchor in re.findall(r"\]\(#([^)]+)\)", self.readme):
            self.assertIn(anchor, headings)

    def test_example_handles_edge_cases(self):
        player = PlayerProcess(EXAMPLE)
        self.addCleanup(player.close)
        for fn in ("build", "command", "engage", "battle"):
            self.assertIsNone(player.call(fn, self.sample[fn])[1])
        bare = dict(self.sample["command"], my_armies=[], enemy_armies=[])
        self.assertIsNone(player.call("command", bare)[1])
        for owner in ("me", "F2"):          # 統一前夕、以及只剩部隊沒有城
            cities = {c: dict(v, owner=owner) for c, v in bare["cities"].items()}
            state = dict(self.sample["command"], cities=cities)
            self.assertIsNone(player.call("command", state)[1], owner)

    def test_player_kit_contains_only_player_files(self):
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(docs.make_kit(ROOT, folder)) as kit:
                self.assertEqual(sorted(os.path.basename(n) for n in kit.namelist()),
                                 ["README.md", "my_strategy.py", "sample_input.json"])


if __name__ == "__main__":
    unittest.main()
