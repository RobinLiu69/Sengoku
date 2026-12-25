"""系統測試：亂七八糟的輸入、整場比賽、回放與戰報、程式沙箱、文件同步。執行：python -m unittest discover tests"""
import base64
import json
import os
import random
import re
import tempfile
import unittest
import unittest.mock
import zipfile
import zlib

from helpers import BOTS, BOW, EXAMPLE, ROOT, SPEAR, give, place, ready

from sengoku_engine import catalog, docs, realm, sandbox
from sengoku_engine.catalog import RULES
from sengoku_engine.match import Match
from sengoku_engine.orders import Orders
from sengoku_engine.replay import ARMY_FIELDS, Packer
from sengoku_engine.report import Report
from sengoku_engine.sandbox import MAX_CRASHES, LoadError, LocalPlayer, PlayerProcess
from sengoku_engine.war import enlist, find_players, play_war, run_wars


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
                "soldiers": rng.randint(5, 400), "row": rng.choice(list(catalog.ROWS))}
        if rng.random() < 0.15:
            spec[rng.choice(list(spec))] = self.junk()
        return spec

    def call(self, fn, state):
        rng = self.rng
        json.dumps(state, allow_nan=False)
        if rng.random() < 0.05:
            return self.junk(), None
        if fn == "build":
            return {"doctrine": rng.choice([*realm.DOCTRINES, self.junk()]), "tax": rng.choice([*realm.REALM["tax"], self.junk()]),
                    "research": rng.choice([rng.sample(list(realm.TECHS), 5), self.junk()]),
                    "armies": [{"name": self.junk(), "formation": self.junk(), "leader": rng.choice([*realm.LEADERS, self.junk()]),
                                "squads": [self.squad() for _ in range(6)]} for _ in range(6)]}, None
        if fn == "engage":
            pick = [*state["powers"], "all", "F99"]
            stance = ["attack", "hold", "avoid", self.junk()]
            return rng.choice([*stance, {rng.choice(pick): rng.choice(stance) for _ in range(3)}]), None
        if fn == "battle":
            ids = [s["id"] for s in state["my_squads"]] + ["all"]
            foes = [s["id"] for s in state["enemy_squads"]] + [self.junk()]
            plan = {i: {"do": rng.choice(list(catalog.ACTIONS) + [self.junk()]), "target": rng.choice(foes),
                        "row": rng.choice([*catalog.ROWS, self.junk()])} for i in ids if rng.random() < 0.8}
            if rng.random() < 0.3:
                plan["formation"] = rng.choice([*catalog.FORMATIONS, self.junk()])
            return plan, None
        armies = [a["id"] for a in state["my_armies"]] + [self.junk()]
        squads = [s["id"] for a in state["my_armies"] for s in a["squads"]] + [self.junk()]
        nations = [*state["factions"], self.junk()]
        orders = [self.junk() for _ in range(rng.randint(0, 2))]
        for _ in range(rng.randint(0, 20)):
            kind = rng.choice([*Orders.KINDS, "move", "move", "move", self.junk()])
            to = {"transfer": armies + ["new"], "merge": armies, "pact": nations, "break": nations, "envoy": nations}
            order = {"type": kind, "army": rng.choice(armies), "squad": self.squad() if kind == "recruit" else rng.choice(squads),
                     "to": rng.choice(to.get(str(kind)) or self.places[:8] + [self.junk()]), "route": rng.choice(["any", "land"]),
                     "city": rng.choice(self.places[:8]), "squads": [self.squad()], "name": self.junk(), "text": self.junk()}
            for key, table in (("formation", catalog.FORMATIONS), ("row", catalog.ROWS), ("gear", catalog.GEARS), ("pace", realm.PACES),
                               ("mode", realm.SIEGES), ("leader", realm.LEADERS), ("building", realm.BUILDINGS), ("ship", realm.SHIPS),
                               ("tech", realm.TECHS), ("rate", realm.REALM["tax"]), ("kind", realm.PACTS), ("act", realm.PLOTS)):
                order[key] = rng.choice([*table, self.junk()])
            for key, top in (("soldiers", 300), ("count", 5), ("rice", 200), ("gold", 200), ("days", 90)):
                order[key] = rng.choice([rng.randint(-5, top), rng.randint(1, top), self.junk()])
            orders.append({k: v for k, v in order.items() if k == "type" or rng.random() < 0.95})
        return orders + self.reorganize(state["my_armies"]), None

    def reorganize(self, armies):
        """在同一座城的部隊之間反覆改編，專門找士兵或大將被複製的情況。"""
        rng, orders, camps = self.rng, [], {}
        for army in armies:
            camps.setdefault(army["city"], []).append(army)
        camps.pop(None, None)
        for camp in camps.values():
            for _ in range(5):
                one, two = rng.choice(camp), rng.choice(camp)
                squad = rng.choice(one["squads"])
                orders.append(rng.choice([
                    {"type": "merge", "army": one["id"], "to": two["id"]},
                    {"type": "transfer", "squad": squad["id"], "to": rng.choice([two["id"], "new"]), "soldiers": rng.choice([None, 10])},
                    {"type": "row", "squad": squad["id"], "row": rng.choice(list(catalog.ROWS))},
                    {"type": "equip", "squad": squad["id"], "armor": rng.choice(["none", "haraate"]), "gear": "none"},
                    {"type": "recruit", "army": one["id"], "squad": self.squad()},
                    {"type": "appoint", "army": one["id"], "leader": rng.choice(list(realm.LEADERS))}]))
        return orders


class RobustnessTest(unittest.TestCase):
    STRAITS = ["yuzuki", "mihara", "takamatsu", "okayama", "sumoto", "saika"]       # 瀨戶內海沿岸，容易打海戰

    def test_garbage_input_never_breaks_the_match(self):
        battles, fallen, kinds = 0, 0, set()
        for seed in range(16):
            region, homes, days = (("chubu", None, 200), ("west", self.STRAITS, 80))[seed % 2]
            match = Match([Chaos(seed * 100 + i) for i in range(6)], seed, region, homes, max_days=days)
            base, apply = match.record, match.apply_orders

            def order(faction, orders, match=match, apply=apply):
                """下令只能靠徵兵增加士兵。"""
                if match.day > 40 and faction.id in ("F1", "F2"):       # 亂打很少攻得下城：讓兩國門戶洞開，才測得到滅亡
                    for city in match.owned(faction.id):
                        city.defense = min(city.defense, 1.0)
                before, raised = faction.soldiers, faction.stats["raised"]
                apply(faction, orders)
                self.assertLessEqual(faction.soldiers - before, faction.stats["raised"] - raised)
            match.apply_orders = order

            def record(match=match, base=base):
                owners = {c.owner for c in match.cities.values()}
                for faction in match.factions.values():
                    self.assertEqual(faction.alive, faction.id in owners or match.day == 0)
                    self.assertGreaterEqual(faction.gold, 0)
                    self.assertGreaterEqual(faction.rice, 0)
                    self.assertGreaterEqual(min(faction.ships.values(), default=0), 0)
                    self.assertLessEqual(len(faction.techs), len(set(faction.techs)))
                    for other, pact in faction.pacts.items():
                        self.assertEqual(match.factions[other].pacts[faction.id], pact)
                    self.assertLessEqual(len(faction.armies), RULES["max_armies"])
                    self.assertLessEqual(len(faction.leaders), faction.leader_limit)
                    for things in (faction.leaders, [s for a in faction.armies for s in a.squads]):
                        self.assertEqual(len(things), len(set(map(id, things))))
                    for army in faction.armies:
                        self.assertTrue(1 <= len(army.squads) <= RULES["max_squads"])
                        self.assertNotEqual(army.city is None, army.road is None)
                        self.assertEqual(len({s.loadout for s in army.squads}) <= len(army.squads), True)
                        for squad in army.squads:
                            self.assertGreaterEqual(squad.soldiers, 1)
                            self.assertTrue(0 <= squad.morale <= squad.max_morale + 1e-6)
                for city in match.cities.values():
                    self.assertTrue(0 <= city.defense <= city.max_defense)
                    self.assertTrue(0 <= city.loyalty <= 100)
                    self.assertLessEqual(len(city.buildings) + bool(city.project), city.slots)
                    self.assertGreaterEqual(city.recruit_left, 0)
                base()
            match.record = record
            match.play()
            self.assertEqual(sorted(f.rank for f in match.factions.values()), [1, 2, 3, 4, 5, 6])
            json.dumps(match.replay(), allow_nan=False)
            battles += sum(len(f["battles"]) for f in match.frames)
            kinds |= {b["kind"] for f in match.frames for b in f["battles"]}
            fallen += sum(not f.alive for f in match.factions.values())
        self.assertGreater(battles, 60)
        self.assertGreater(fallen, 5)
        self.assertEqual(kinds, {"city", "field", "sea"})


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
        self.assertEqual(data["last"], self.wars[0]["days"])
        self.assertEqual(len({f["color"] for f in data["nations"]}), 6)
        self.assertEqual(set(data["map"]["cities"][0]), {"name", "region", "x", "y", "terrain", "castle", "trait", "port", "slots"})
        self.assertNotRegex(page, r'(src|href)="https?://')

    def test_replay_keeps_every_detail_of_every_army(self):
        """點選部隊看到的資料，每一天都要和引擎當天的紀錄一致。"""
        raw, _ = play_war(self.entries, 5, "chubu", max_days=90)
        data = json.loads(json.dumps(Packer(raw).pack()))
        armies = {a["id"]: a for a in data["armies"]}
        cities = list(raw["map"]["cities"])

        def value(track, day):
            now, seen = 0, None
            for gap, item in zip(track[::2], track[1::2]):
                now += gap
                if now > day:
                    break
                seen = item
            return seen
        latest, checked = {}, 0
        for day, frame in enumerate(raw["frames"]):
            for aid, spot, state, _, food, power, head, squads in frame["armies"]:
                army = armies[aid]
                spot = cities.index(spot) if isinstance(spot, str) else [cities.index(spot[0]), cities.index(spot[1]), spot[2]]
                for key, expected in (("spot", spot), ("state", state), ("food", food), ("power", power)):
                    self.assertEqual(value(army[key], day), expected, (day, aid, key))
                old = latest.setdefault(aid, [None, None])
                latest[aid] = old = [head or old[0], squads or old[1]]
                for key, expected in zip(ARMY_FIELDS, old[0]):
                    if key != "goal":
                        self.assertEqual(value(army[key], day), json.loads(json.dumps(expected)), (day, aid, key))
                shown = [[*data["kits"][s[0]], *s[1:]] for s in value(army["squads"], day)]
                self.assertEqual(shown, json.loads(json.dumps(old[1])), (day, aid))
                checked += 1
        self.assertGreater(checked, 500)

    def test_reports_cover_every_section(self):
        for entry in self.entries:
            text = self.read(f"report_{entry['tag']}_1.md")
            for title in ("結果", "自動診斷", "國力走勢", "轉捩點", "關鍵數字", "重要會戰", "編成表現", "執行問題"):
                self.assertIn(f"## {title}", text)
        self.assertIn("broken.py", self.read("index.html"))

    def test_diagnosis_points_out_weapons_that_cannot_reach(self):
        module = {}
        exec("""
def build(info):
    line = {"unit": "ronin", "weapon": "katana", "armor": "none", "gear": "none", "soldiers": 200}
    return {"armies": [{"squads": [dict(line, row="front"), dict(line, row="rear")]}]}
def command(state):
    foes = [c for c, v in state["cities"].items() if v["owner"] != "me"]
    return [{"type": "move", "army": a["id"], "to": foes[0]} for a in state["my_armies"]]
def engage(state): return "attack"
""", module)
        match = Match([LocalPlayer(module), LocalPlayer(module)], 1, "chubu", ["gifu", "kiyosu"], max_days=60)
        match.play()
        text = Report(match.replay(), "F1").render({"issues": [], "printed": ""}, 1)
        self.assertIn("**後排無法出手**：打刀", text)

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
                     "def g(): yield\ng().gi_frame", "syntax error here",
                     "match len:\n case object(__self__=x): pass", "match 1:\n case int(x): pass", "from functools import __dict__",
                     "import enum\nenum.Enum._convert_('X', 'os', len)", "import enum\nenum.global_enum",
                     "import string\nstring.Formatter", "import functools\nfunctools.update_wrapper(len, len, ('__self__',))",
                     "from dataclasses import dataclass\ndataclass(type('X', (), {'__annotations__': {'a()': int}}))"):
            with self.assertRaises(LoadError, msg=code):
                self.player(self.BASE + code)
        with self.assertRaises(LoadError):
            self.player("def build(info): return {}")       # 缺少 command

    def test_even_the_real_modules_cannot_touch_anything(self):
        """假設前幾道檢查都被繞過，玩家行程本身也沒有開檔與操作其他行程的能力。"""
        with open(sandbox.WORKER, encoding="utf-8") as file:
            source = file.read()
        hook = '    safe["__import__"] = guarded_import\n'
        self.assertEqual(source.count(hook), 1)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        leaky = os.path.join(folder.name, "leaky.py")
        with open(leaky, "w", encoding="utf-8") as file:
            file.write(source.replace(hook, hook + '    safe["REAL"] = (os, io)\n'))
        attempts = ["io.open(path)", "io.FileIO(path)", "os.open(path, 0)", "os.listdir('.')", "os.kill(os.getppid(), 0)", "os.system('exit')"]
        code = self.BASE + "def engage(state):\n    path, (os, io), found = state['path'], REAL, []\n" + "".join(
            f"    try:\n        {a}\n        found.append({a!r})\n    except PermissionError: pass\n" for a in attempts) + "    return found\n"
        sandbox.Nursery.shutdown()
        self.addCleanup(sandbox.Nursery.shutdown)
        with unittest.mock.patch.object(sandbox, "WORKER", leaky):
            self.assertEqual(self.player(code).call("engage", {"path": leaky}), ([], None))

    def test_odd_characters_never_break_the_reports(self):
        player = self.player(self.BASE + "def engage(s):\n    print('\\ud800')\n    raise ValueError('\\ud800')\n")
        _, error = player.call("engage", {})
        (error + "".join(player.printed)).encode("utf-8")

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
        kinds = set()
        for name in ("match", "campaign", "domestic", "orders"):
            with open(os.path.join(ROOT, "sengoku_engine", f"{name}.py"), encoding="utf-8") as file:
                kinds |= set(re.findall(r'self\.event\("(\w+)"', file.read()))
        self.assertGreater(len(kinds), 20)
        for kind in kinds - {"end"}:
            self.assertIn(f"`{kind}`", self.readme, kind)

    def test_readme_order_examples_are_accepted(self):
        """README 每一種指令的範例，在條件成立時都能執行。"""
        examples = re.findall(r'^\| `(\{"type".*?\})` \|', self.readme, re.M)
        self.assertEqual({json.loads(e.replace("{...}", "{}").replace("[...]", "[]"))["type"] for e in examples}, set(Orders.KINDS))
        for text in examples:
            order = text.replace('"squad": {...}', '"squad": ' + json.dumps(dict(SPEAR, soldiers=20)))
            order = json.loads(order.replace("[...]", json.dumps([dict(SPEAR, soldiers=20)])))
            match = ready({"build": lambda i: {"armies": [
                {"squads": [dict(SPEAR, soldiers=60, unit="samurai"), dict(BOW, soldiers=150)]}, {"squads": [SPEAR]}]}}, {}, {})
            one, two = match.factions["F1"], match.factions["F2"]
            give(match, "F1", "nagashima")
            if order["type"] == "demolish":
                match.cities["gifu"].buildings.append(order["building"])
            if order["type"] == "break":
                one.pacts["F2"] = two.pacts["F1"] = {"kind": "truce", "until": 50}
            if order["type"] == "plot":
                give(match, "F2", order["city"])
                place(match, one.armies[1], order["city"])
            match.apply_orders(one, [order])
            self.assertEqual(one.errors, [], text)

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
