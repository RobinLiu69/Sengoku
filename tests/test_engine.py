"""引擎測試。執行：python -m unittest discover tests"""
import json
import os
import random
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sengoku_engine import catalog, docs  # noqa: E402
from sengoku_engine.battle import Battle  # noqa: E402
from sengoku_engine.league import play_match  # noqa: E402
from sengoku_engine.match import Match  # noqa: E402
from sengoku_engine.model import Army, City, RuleError, check_loadout, muster, unit_price  # noqa: E402
from sengoku_engine.sandbox import CALL_TIMEOUT, MAX_CRASHES, LoadError, PlayerProcess  # noqa: E402
from sengoku_engine.worldmap import MAPS, TRAITS  # noqa: E402

SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "none", "soldiers": 100, "row": "front"}
RIDER = {"unit": "cavalry", "weapon": "bajo_yari", "armor": "domaru", "gear": "none", "soldiers": 100, "row": "front"}
BOW = {"unit": "archer", "weapon": "yumi", "armor": "none", "gear": "none", "soldiers": 100, "row": "rear"}


class Local:
    """在同一行程內執行的玩家（測試用）。"""

    def __init__(self, **hooks):
        self.name, self.author, self.hooks = "測試", "", hooks

    def has(self, fn):
        return fn in self.hooks

    def call(self, fn, state):
        return self.hooks[fn](json.loads(json.dumps(state))), None


def one_army(*squads, **extra):
    return lambda info: {"armies": [dict({"squads": [dict(s) for s in squads]}, **extra)]}


def ready(west, east, seed=1):
    """建立比賽並完成開局編成，由測試自行逐日推進。"""
    match = Match(west, east, seed)
    for side in ("west", "east"):
        if match.players[side].has("build"):
            muster(match.factions[side], match.players[side].call("build", match.build_state(side))[0])
    return match


def march_to(target):
    return lambda state: [{"type": "move", "army": a["id"], "to": target} for a in state["my_armies"]]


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

    def test_maps_are_mirrored(self):
        for data in MAPS.values():
            by_place = {(c["x"], c["y"]): cid for cid, c in data["cities"].items()}
            mirror = {cid: by_place[data["width"] - c["x"], c["y"]] for cid, c in data["cities"].items()}
            self.assertEqual(mirror[data["capitals"]["west"]], data["capitals"]["east"])
            for cid, city in data["cities"].items():
                self.assertIn(city["trait"], TRAITS)
                twin = data["cities"][mirror[cid]]
                for field in ("income", "defense", "recruit", "terrain", "trait"):
                    self.assertEqual(city[field], twin[field], cid)
            roads = {frozenset(r[:2]): r[2] for r in data["roads"]}
            self.assertEqual(roads, {frozenset(mirror[c] for c in pair): n for pair, n in roads.items()})


class RulesTest(unittest.TestCase):
    def test_muster_respects_budget_and_rules(self):
        rich = dict(SPEAR, unit="hatamoto", armor="nanban")
        bad = dict(SPEAR, unit="peasant", weapon="tanegashima")
        match = ready(Local(build=lambda i: {"armies": [{"squads": [bad] + [rich] * 5}] * 9}), Local())
        faction = match.factions["west"]
        self.assertGreaterEqual(faction.gold, 0)
        self.assertLessEqual(len(faction.armies), 5)
        spent = sum(a.value for a in faction.armies)
        self.assertEqual(spent + faction.gold, catalog.RULES["start_gold"])
        self.assertTrue(all(s.unit == "hatamoto" for a in faction.armies for s in a.squads))

    def test_march_takes_ceil_days_and_captures_city(self):
        match = ready(Local(build=one_army(SPEAR, SPEAR, SPEAR, SPEAR), command=march_to("kiyosu")), Local())
        army = match.factions["west"].armies[0]
        self.assertEqual(army.speed, 3)
        match.play_day()
        self.assertEqual((army.city, army.road["done"]), (None, 3))
        match.play_day()
        self.assertEqual(army.city, "kiyosu")
        self.assertLess(match.cities["kiyosu"].defense, 60)
        match.play_day()
        self.assertEqual(match.cities["kiyosu"].owner, "west")

    def test_capturing_capital_wins(self):
        siege = {"unit": "engineer", "weapon": "yari", "armor": "none", "gear": "hashigo", "soldiers": 100}
        match = Match(Local(build=one_army(*[siege] * 5), command=march_to("odawara")), Local(command=lambda s: []), 1)
        result = match.play()
        self.assertEqual(result["winner"], "west")
        self.assertLess(result["days"], catalog.RULES["max_days"])

    def test_no_battle_unless_someone_attacks(self):
        for east_choice, fights in (("hold", False), ("avoid", False), ("attack", True)):
            match = ready(Local(build=one_army(SPEAR), command=march_to("kawanakajima"), engage=lambda s: "hold"),
                          Local(build=one_army(SPEAR), command=march_to("kawanakajima"),
                                engage=lambda s, c=east_choice: c))
            battles = 0
            for _ in range(8):
                match.play_day()
                battles += len(match.day_battles)
            self.assertEqual(battles > 0, fights, east_choice)

    def test_armies_pass_each_other_on_roads(self):
        match = ready(Local(build=one_army(SPEAR), command=march_to("odawara")),
                      Local(build=one_army(SPEAR), command=march_to("azuchi")))
        west, east = match.factions["west"].armies[0], match.factions["east"].armies[0]
        for army, a, b in ((west, "gifu", "kawanakajima"), (east, "kawanakajima", "gifu")):
            army.city, army.road = None, {"from": a, "to": b, "done": 3, "length": 7}
        match.play_day()
        self.assertFalse(match.day_battles)

    def test_fog_of_war(self):
        seen = []

        def watch(state):
            seen.append([a["id"] for a in state["enemy_armies"]])
            return []
        ninja = {"unit": "ninja", "weapon": "shuriken", "soldiers": 50}
        match = ready(Local(build=one_army(SPEAR), command=watch), Local(build=lambda i: {"armies": [
            {"squads": [SPEAR]}, {"squads": [ninja]}]}))
        plain, stealth = match.factions["east"].armies
        match.play_day()
        plain.city = stealth.city = "gifu"          # 安土的鄰城
        match.play_day()
        plain.city = stealth.city = "kawanakajima"  # 視野外
        match.play_day()
        self.assertEqual(seen, [[], ["E1"], []])

    def test_supply_and_starvation(self):
        match = ready(Local(build=one_army(SPEAR)), Local())
        army = match.factions["west"].armies[0]
        army.city = "kawanakajima"
        match.cities["kawanakajima"].max_defense = match.cities["kawanakajima"].defense = 10 ** 6
        for _ in range(catalog.RULES["base_food"] - 1):
            match.play_day()
        self.assertEqual((army.food, army.soldiers), (1, 100))
        match.play_day()
        self.assertEqual((army.food, army.soldiers), (0, 92))

    def test_recruiting_limits_and_discount(self):
        match = ready(Local(build=one_army(dict(SPEAR, soldiers=50))), Local())
        faction = match.factions["west"]
        gold = faction.gold
        match.apply_orders("west", [
            {"type": "reinforce", "squad": "W1-1", "soldiers": 50},
            {"type": "reinforce", "squad": "W1-1", "soldiers": 1},                      # 超過 100 人
            {"type": "recruit", "army": "W1", "squad": dict(SPEAR, soldiers=80)},       # 超過當日徵兵上限
            {"type": "raise", "city": "gifu", "squads": [SPEAR]}])                      # 不是我方城池
        self.assertEqual(faction.gold, gold - 500)
        self.assertEqual(len(faction.errors), 3)
        self.assertEqual(unit_price("cavalry", "yumi", "none", "none", "horse"), 18 * 0.75)

    def test_transfer_and_redirect(self):
        match = ready(Local(build=one_army(SPEAR, BOW)), Local())
        match.apply_orders("west", [{"type": "transfer", "squad": "W1-2", "to": "new", "name": "弓隊"},
                                    {"type": "move", "army": "W1", "to": "gifu"}])
        self.assertEqual([len(a.squads) for a in match.factions["west"].armies], [1, 1])
        army = match.factions["west"].armies[0]
        match.march(army)
        match.apply_orders("west", [{"type": "move", "army": "W1", "to": "azuchi"}])
        match.march(army)
        self.assertEqual(army.city, "azuchi")


class BattleTest(unittest.TestCase):
    def fight(self, west, east, west_orders=None, east_orders=None, seed=0, owner=None):
        armies = {}
        for side, squads in (("west", west), ("east", east)):
            army = Army("W1" if side == "west" else "E1", side, side, "gyorin", "x")
            army.moved = True
            for spec in squads:
                army.add(dict(spec))
            armies[side] = [army]
        city = City("x", dict(MAPS["tokaido"]["cities"]["kawanakajima"]), owner)
        plans = {"west": west_orders, "east": east_orders}
        notes = []
        battle = Battle(city, armies, "sunny", random.Random(seed),
                        lambda side, state: plans[side](state) if plans[side] else None,
                        lambda side, text: notes.append(text))
        report = battle.run()
        return report, armies, battle, notes

    def losses(self, side, *args, **kwargs):
        report = [self.fight(*args, seed=s, **kwargs)[0]["summary"][side] for s in range(10)]
        return sum(r["before"] - r["after"] for r in report)

    def test_guarding_spears_punish_charge(self):
        def charge(state):
            return {"all": {"do": "charge" if state["round"] == 1 else "guard"}}
        guard = self.losses("west", [RIDER], [SPEAR], charge, lambda s: {"all": "guard"})
        idle = self.losses("west", [RIDER], [SPEAR], charge, lambda s: {"all": "attack" if s["round"] > 1 else "shift"})
        self.assertGreater(guard, idle)

    def test_infantry_cannot_strike_in_first_round(self):
        _, _, battle, _ = self.fight([SPEAR], [SPEAR], lambda s: {"all": "attack"}, lambda s: {"all": "attack"})
        self.assertEqual([row[1] for row in battle.log[1]], [100, 100])
        self.assertLess(battle.log[2][0][1], 100)

    def test_rear_is_protected_from_melee_until_front_falls(self):
        def aim(state):
            for squad in state["my_squads"]:
                self.assertNotIn("E1-2", squad["targets"] if any(e["row"] == "front" for e in state["enemy_squads"]) else {})
            return {"W1-1": {"do": "attack", "target": "E1-2"}}
        self.fight([SPEAR], [SPEAR, BOW], aim)

    def test_retreat_gives_victory_to_other_side(self):
        report, armies, _, _ = self.fight([SPEAR], [SPEAR], lambda s: {"all": {"do": "retreat"}})
        self.assertEqual(report["winner"], "east")
        self.assertGreater(armies["west"][0].soldiers, 80)

    def test_walls_help_defender(self):
        def mirror(state):
            return {"all": {"do": "attack"}}
        open_field = self.losses("east", [SPEAR], [SPEAR], mirror, mirror)
        walled = self.losses("east", [SPEAR], [SPEAR], mirror, mirror, owner="east")
        self.assertLess(walled, open_field)

    def test_invalid_orders_fall_back_to_default(self):
        _, _, _, notes = self.fight([BOW], [SPEAR], lambda s: {"W1-1": {"do": "charge"}, "Z": {"do": "attack"}})
        self.assertTrue(any("近戰武器" in n for n in notes))
        self.assertTrue(any("沒有小隊" in n for n in notes))


class Chaos:
    """亂回傳各種垃圾的玩家，用來確認引擎不會當掉。"""
    JUNK = [None, True, -1, 0, 1e308, float("inf"), float("nan"), "", "attack", "W1", "E1-1", [], [[]], {}, {"do": []},
            "gifu", "front", 50, "ashigaru", "yari", {"type": "move"}, "new", "all"]

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.name, self.author = "亂", ""

    def has(self, fn):
        return True

    def junk(self):
        return self.rng.choice(self.JUNK)

    def squad(self):
        rng = self.rng
        spec = {"unit": rng.choice(list(catalog.UNITS)), "weapon": rng.choice(list(catalog.WEAPONS)),
                "armor": rng.choice(list(catalog.ARMORS)), "gear": rng.choice(list(catalog.GEARS)),
                "soldiers": rng.randint(5, 105), "row": rng.choice(["front", "rear"])}
        if rng.random() < 0.15:
            spec[rng.choice(list(spec))] = self.junk()
        return spec

    def call(self, fn, state):
        rng = self.rng
        json.dumps(state)
        if rng.random() < 0.05:
            return self.junk(), None
        if fn == "build":
            return {"armies": [{"name": self.junk(), "formation": self.junk(),
                                "squads": [self.squad() for _ in range(6)]} for _ in range(4)]}, None
        if fn == "engage":
            return rng.choice(["attack", "hold", "avoid", self.junk()]), None
        if fn == "battle":
            ids = [s["id"] for s in state["my_squads"]] + ["all"]
            foes = [s["id"] for s in state["enemy_squads"]] + [self.junk()]
            return {i: {"do": rng.choice(list(catalog.ACTIONS) + [self.junk()]), "target": rng.choice(foes)}
                    for i in ids if rng.random() < 0.8}, None
        armies = [a["id"] for a in state["my_armies"]] + [self.junk()]
        squads = [s["id"] for a in state["my_armies"] for s in a["squads"]] + [self.junk()]
        orders = [self.junk() for _ in range(rng.randint(0, 2))]
        for _ in range(rng.randint(0, 10)):
            kind = rng.choice(["move", "move", "move", "formation", "row", "recruit", "reinforce", "raise", "equip",
                               "transfer", self.junk()])
            orders.append({
                "type": kind, "army": rng.choice(armies), "squad": self.squad() if kind == "recruit" else rng.choice(squads),
                "to": rng.choice(armies + ["new"]) if kind == "transfer" else rng.choice(list(state["cities"]) + [self.junk()]),
                "formation": rng.choice(list(catalog.FORMATIONS) + [self.junk()]), "row": rng.choice(["front", "rear", self.junk()]),
                "soldiers": rng.choice([rng.randint(-5, 60), self.junk()]), "city": rng.choice(list(state["cities"])),
                "squads": [self.squad()], "gear": rng.choice(list(catalog.GEARS)), "name": self.junk()})
        return orders, None


class RobustnessTest(unittest.TestCase):
    def test_garbage_input_never_breaks_the_match(self):
        battles = 0
        for seed in range(60):
            match = Match(Chaos(seed), Chaos(seed + 1000), seed)
            check = match.record

            def record(match=match, check=check):
                for faction in match.factions.values():
                    self.assertGreaterEqual(faction.gold, 0)
                    self.assertLessEqual(len(faction.armies), 5)
                    for army in faction.armies:
                        self.assertTrue(1 <= len(army.squads) <= 6)
                        self.assertNotEqual(army.city is None, army.road is None)
                        for squad in army.squads:
                            self.assertTrue(1 <= squad.soldiers <= 100)
                            self.assertTrue(0 <= squad.morale <= squad.max_morale)
                check()
            match.record = record
            match.play()
            replay = json.dumps(match.replay(), allow_nan=False)
            self.assertIn("frames", replay)
            battles += sum(len(f["battles"]) for f in match.frames)
        self.assertGreater(battles, 100)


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


class DocumentTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as file:
            self.readme = file.read()

    def test_readme_tables_are_in_sync(self):
        self.assertEqual(docs.render_readme(self.readme), self.readme, "請執行 python sengoku.py docs")

    def test_handwritten_numbers_match_engine(self):
        self.assertIn(f"限時 {CALL_TIMEOUT:g} 秒", self.readme)
        self.assertIn(f"累計 {MAX_CRASHES} 次", self.readme)
        self.assertIn(f"舊裝備 × {catalog.RULES['equip_refund']}", self.readme)
        from sengoku_engine import worker
        listed = re.search(r"可用模組：(.*)。", self.readme)[1]
        self.assertEqual(set(re.findall(r"`(\w+)`", listed)), set(worker.ALLOWED_MODULES) - {"__future__"})

    def test_documented_fields_match_sample(self):
        """README 提到的欄位都存在，實際的欄位也都有寫進 README。"""
        with open(os.path.join(ROOT, "examples", "sample_input.json"), encoding="utf-8") as file:
            sample = json.load(file)
        fields = set()
        for name in ("build", "command", "engage", "battle"):
            fields |= set(sample[name])
        fields |= set(sample["command"]["me"]) | set(sample["command"]["cities"]["azuchi"])
        fields |= set(sample["command"]["my_armies"][0]) | set(sample["command"]["my_armies"][0]["squads"][0])
        fields |= set(sample["battle"]["my_squads"][0])
        for field in fields:
            self.assertRegex(self.readme, rf"`{field}`", field)

    def test_readme_order_examples_are_accepted(self):
        examples = [m for m in re.findall(r'^\| `(\{"type".*?\})` \|', self.readme, re.M)]
        self.assertEqual(len(examples), 8)
        for text in examples:
            text = text.replace('"squad": {...}', '"squad": ' + json.dumps(dict(SPEAR, soldiers=20)))
            order = json.loads(text.replace("[...]", json.dumps([dict(SPEAR, soldiers=20)])))
            match = ready(Local(build=lambda i: {"armies": [
                {"squads": [dict(SPEAR, soldiers=60, unit="samurai"), SPEAR]}, {"squads": [SPEAR]}]}), Local())
            match.apply_orders("west", [order])
            self.assertEqual(match.factions["west"].errors, [], text)

    def test_example_plays_cleanly_on_both_sides(self):
        example = os.path.join(ROOT, "examples", "my_strategy.py")
        for west, east, side in ((example, "hojo", "west"), ("oda", example, "east")):
            paths = [p if os.path.isabs(p) else os.path.join(ROOT, "bots", p + ".py") for p in (west, east)]
            replay, notes = play_match(*paths, seed=5)
            self.assertFalse([n for n in notes[side]["issues"] if "執行失敗" in n or "編成" in n], notes[side])
            again, _ = play_match(*paths, seed=5)
            self.assertEqual(replay, again, "同一種子必須能重現")


if __name__ == "__main__":
    unittest.main()
