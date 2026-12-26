"""一場天下爭霸：建立戰場、每日流程、滅國與統一，以及給回放的紀錄。

規則分散在五個部分：sight（視野、報告與玩家的 state）、intel（使番、細作與虛報）、orders（指令）、campaign（行軍、會戰、攻城）、domestic（內政與外交）。
"""
from __future__ import annotations

import gc
import marshal
import random
from collections import deque

from .battle import Lazy
from .campaign import Campaign
from .catalog import RULES
from .climate import Climate
from .domestic import Domestic
from .intel import Intel
from .model import City, Faction, muster
from .orders import Orders
from .realm import HARVESTS, REALM
from .sandbox import call_many
from .sight import Vision
from .worker import expand
from .worldmap import CITIES_PER_FACTION, REGIONS, load_map, pick_homes, routes


def condense(issues):
    """合併每天重複的相同問題，例如「第 3 天起共 20 次：...」。"""
    groups = {}
    for issue in issues:
        day, _, text = issue.partition("：")
        groups.setdefault(text, []).append(day)
    return [f"{days[0]}：{text}" if len(days) == 1 else f"{days[0]}起共 {len(days)} 次：{text}"
            for text, days in groups.items()]


MAX_ISSUES = 5000               # 每國最多記錄幾筆執行問題
SECRETS = ("envoy", "spy", "intercept", "exposed", "trace", "plot")       # 只有當事國知道、但回放會公開的事件


class Match(Vision, Intel, Orders, Campaign, Domestic):
    def __init__(self, players, seed=0, map_id="japan", homes=None, max_days=None):
        """players：玩家物件的 list，需有 name、author、has（函式名）、setup(static)、call（函式名, 參數）->（結果, 錯誤）。

        homes：依玩家順序指定居城；省略時自動挑選並隨機分配。
        """
        gc.set_threshold(50000, 20, 100)        # 回放的紀錄整場只增不減，反覆掃描只是白費時間
        self.rng = random.Random(seed)
        self.seed = seed
        self.max_days = max_days or RULES["max_days"]
        self.world = load_map(map_id)
        limit = len(self.world["cities"]) // CITIES_PER_FACTION
        if not 2 <= len(players) <= limit:
            raise ValueError(f"{self.world['name']}需要 2~{limit} 位玩家，目前 {len(players)} 位")
        self.cities = {cid: City(cid, data) for cid, data in self.world["cities"].items()}
        self.landmarks = {}     # {道路兩端: 地名}
        for a, b, length, kind, landmark in self.world["roads"]:
            for one, two in ((a, b), (b, a)):
                self.cities[one].neighbors[two], self.cities[one].roads[two] = length, kind
                self.cities[one].port = self.cities[one].port or kind == "sea"
            self.landmarks[frozenset((a, b))] = landmark
        self.paths = {"any": routes(map_id), "land": routes(map_id, False)}     # {路線: （路程, 下一座城）}
        self.distance = self.paths["any"][0]
        self.place = {cid: i for i, cid in enumerate(self.cities)}      # 每座城排第幾，回放用它代替城池 id
        self.reach = {}         # 視野快取：{（城, 半徑）: 半徑內的城池}
        self.sighted = {}       # 視野快取：{國家: （觀測點, 視野）}
        self.ridden = {}        # 使番天數快取，見 rides()
        self.diary = deque(maxlen=REALM["intel"]["max_delay"] + 1)      # 最近幾天早晨的全國實況，今天的在最前面
        self.murk = self.rng.getrandbits(32)        # 遠望誤差的種子
        if homes is None:
            homes = pick_homes(self.world, self.distance, len(players), self.rng)
            self.rng.shuffle(homes)
        self.players, self.factions = {}, {}
        for index, (player, home) in enumerate(zip(players, homes), 1):
            fid = f"F{index}"
            self.players[fid] = player
            self.factions[fid] = Faction(fid, player.name, player.author, home)
            self.cities[home].make_home(fid)
        # 給玩家的城池一律由近居城排到遠，讓「取第一個」這類寫法在哪裡開局都合理
        self.order = {fid: sorted(self.cities, key=lambda c: (self.distance[f.home][c], c))
                      for fid, f in self.factions.items()}
        self.day = 0
        self.climate = Climate([r for r in dict.fromkeys(c.region for c in self.cities.values())], self.rng)
        self.result = None
        self.fought = {}                # {部隊 id: 今天的會戰占去一天的多少}
        self.encircled = set()          # 今天被切斷補給的城
        self.ringed = set()             # 昨天就被切斷補給的城：城內的部隊難以脫身
        self.trails = {}                # 今天各部隊走過的路段
        self.estranged = set()          # 今天同盟到期的兩國：{frozenset(國家, 國家)}
        self.gifts = []                 # 路上的贈禮：（送達日, 贈送者, 收受者, 金, 米）
        self.garrison = {}
        self.issues = {fid: [] for fid in self.factions}      # 給主辦者與玩家看的完整問題清單
        self.day_events, self.day_battles = [], []
        self.frames = []
        self.confessions = {}           # 今天捕獲的細作招出的國情，見 sight.Page
        self.dawn = {}                  # 今天早上各國所知的情況 {國家: sight.chronicle()}
        self.insight = []               # 每天的 dawn：（第幾格, 國家, 內容）
        self.drawn = {}                 # 紀錄用：每支部隊、每座城上次寫進回放的內容
        self.history = {fid: [] for fid in self.factions}     # 每日國力，欄位見 HISTORY
        self.refresh_economy()
        world = self.pack_static()
        for fid, player in self.players.items():
            player.setup({"world": marshal.dumps(world), "order": self.order[fid]} if self.packed(fid)
                         else expand(world, self.order[fid]))

    # ---------------------------------------------------------------- 工具
    def alive(self):
        return [f for f in self.factions.values() if f.alive]

    def owned(self, fid):
        return [c for c in self.cities.values() if c.owner == fid]

    def name(self, fid):
        return self.factions[fid].name

    def problem(self, fid, text, detail=""):
        """detail 只給玩家程式看；戰報用不含編號的 text，同類問題才能合併。"""
        if len(self.issues[fid]) < MAX_ISSUES:
            self.issues[fid].append(f"第 {self.day} 天：{text}")
        errors = self.factions[fid].errors
        if len(errors) < 30:
            errors.append(f"{text}（{detail}）" if detail else text)

    def event(self, what, text, involved=(), **data):
        """紀錄事件。involved 是當事國；其他國家要看得到該城或該路段才會得知。"""
        self.day_events.append(dict(type=what, text=text, involved=set(involved), **data))

    def locate(self):
        """重建「哪座城裡有哪些國家的部隊」。"""
        self.garrison = {}
        for faction in self.factions.values():
            for army in faction.armies:
                if army.city:
                    self.garrison.setdefault(army.city, {}).setdefault(faction.id, []).append(army)

    def armies_in(self, city, fid):
        return self.garrison.get(city, {}).get(fid, [])

    @staticmethod
    def occupied(armies):
        """這些部隊的人數是否足以控制一座城，而不只是騷擾。"""
        return sum([a.soldiers for a in armies]) >= RULES["harass"]

    def intruders(self, city, fid):
        """城內對 fid 有敵意的他國部隊共有多少人。"""
        return sum([a.soldiers for other, group in self.garrison.get(city, {}).items() if other != fid and not self.friendly(fid, other)
                    for a in group])

    def ways_out(self, army):
        """部隊能退往哪些鄰城：小股敵軍攔不住大軍。"""
        return [c for c in self.cities[army.city].neighbors if self.intruders(c, army.side) <= army.soldiers * RULES["cordon"]]

    def besieged(self, city, fid):
        """城的出入是否被他國部隊控制。敵軍太少時只是騷擾，城主照常收稅、徵兵；中立城沒有人主持，有部隊來就算。"""
        present = self.garrison.get(city)
        if not present or (len(present) == 1 and fid in present):
            return False
        return not fid or self.intruders(city, fid) >= RULES["harass"]

    def set_command(self, owned):
        """各國指揮得動的部隊數，依城數決定；已經超過的部隊不會解散，但不能再增加。"""
        rule = RULES["command"]
        for faction in self.factions.values():
            faction.army_limit = min(RULES["max_armies"], rule["base"] + rule["city"] * len(owned[faction.id]))

    def ask(self, fn, states):
        """同時呼叫多位玩家的函式；沒寫或出錯的玩家不會出現在結果裡。states 可用 Lazy，輪到該玩家時才準備資料。"""
        fids = [fid for fid in states if self.players[fid].has(fn)]
        jobs = [(self.players[fid], fn, lambda fid=fid: states[fid]) for fid in fids]
        answers = {}
        for fid, (result, error) in zip(fids, call_many(jobs)):
            if error:
                self.problem(fid, f"{fn}() 執行失敗：{error}")
            else:
                answers[fid] = result
        return answers

    def refresh_economy(self):
        """依目前的國家加成重算所有城池的數值與歲入（開局時使用；平日由 tend() 逐城更新）。"""
        for city in self.cities.values():
            faction = self.factions.get(city.owner)
            city.rebuild(faction.bonus if faction else None)
            city.economy(faction.bonus if faction else {}, self.tax_rate(faction))

    # ---------------------------------------------------------------- 比賽流程
    def play(self):
        builds = self.ask("build", Lazy([f.id for f in self.alive()], self.build_state))
        for faction in self.alive():
            if faction.id in builds:
                self.settle(faction, builds[faction.id])
        self.begin()
        while self.result is None:
            self.play_day()
        return self.result

    def settle(self, faction, build):
        """套用 build() 的結果。"""
        notes = muster(faction, self.cities[faction.home], build, lambda army, kind: self.appoint(faction, army, kind))
        for note in notes:
            self.problem(faction.id, f"編成：{note}")

    def begin(self):
        """各國編成完成，準備進入第 1 天。"""
        self.refresh_economy()
        for city in self.cities.values():
            city.defense, city.stores = float(city.max_defense), city.max_stores
            city.recruit_left = city.recruit
        self.locate()
        self.record()

    def play_day(self):
        self.day += 1
        self.ringed = self.encircled
        self.fought, self.encircled, self.trails, self.estranged = {}, set(), {}, set()
        self.day_events, self.day_battles = [], []
        if self.climate.advance(self.day):
            self.announce_harvest()
        alive = self.alive()
        for faction in alive:
            for army in faction.armies:
                army.moved = False

        self.spies_at_work()
        for faction in alive:
            self.haunt(faction)
            self.reach_home(faction)

        # 1. 各國依送達的報告下令，路程一天內的軍令當天生效；隨後處理外交
        states = self.command_states(alive)
        for faction in alive:
            faction.errors = []
        orders = self.ask("command", states)
        self.insight += [(len(self.frames) - 1, f.id, self.dawn[f.id]) for f in alive if f.id in self.dawn]
        for faction in alive:
            self.couriers_arrive(faction)
            self.apply_orders(faction, orders.get(faction.id))
        self.diplomacy()
        self.gifts_arrive()
        # 2. 行軍與路上的遭遇
        self.locate()
        for faction in alive:
            for army in faction.armies:
                self.march(army)
        self.locate()
        self.meetings()
        for faction in alive:
            for army in faction.armies:
                if army.at_sea:
                    self.rough_seas(army)
            self.sweep(faction)
        self.locate()
        # 3. 城內的遭遇  4. 攻城
        busy = [self.cities[cid] for cid in self.cities if cid in self.garrison]
        self.rng.shuffle(busy)          # 避免結算順序偏袒某一方
        for city in busy:
            present = self.garrison.get(city.id, {})
            if len(present) > 1:
                self.encounter(self.city_site(city), present)
        for city in busy:
            self.besiege(city)
        self.locate()
        # 5. 日終結算
        self.end_of_day()
        self.fall_of_nations()
        self.judge()
        alive, owned = self.alive(), self.domains()[0]
        glances = self.glances(alive, owned)
        for faction in alive:
            self.deliver_events(faction, owned[faction.id], glances)
        self.record()

    def announce_harvest(self):
        regions = {}
        for region, kind in self.climate.harvest.items():
            regions.setdefault(kind, []).append(region)
        text = "；".join(f"{'、'.join(REGIONS[r] for r in regions[k])}{HARVESTS[k]['name']}" for k in ("rich", "poor") if k in regions)
        self.event("harvest", f"秋收：{text or '各地平年'}", list(self.factions), crops=dict(self.climate.harvest))

    def fall_of_nations(self):
        """失去全部城池的國家立即滅亡，殘存部隊解散。"""
        owners = {c.owner for c in self.cities.values()}
        fallen = [f for f in self.alive() if f.id not in owners]
        fallen.sort(key=lambda f: f.value)      # 同日滅亡時，殘存兵力多者名次較前
        for faction in fallen:
            faction.rank = len(self.alive())
            faction.alive = False
            faction.fallen_day = self.day
            by = faction.fallen_by
            self.event("eliminated", f"{faction.name}失去所有城池，滅亡" + (f"（亡於{self.name(by)}）" if by else ""),
                       [faction.id], faction=faction.id, by=by)
            faction.armies = []
            for other in faction.pacts:
                self.factions[other].pacts.pop(faction.id, None)
            faction.pacts = {}
        if fallen:
            self.locate()

    def judge(self):
        alive = self.alive()
        if len(alive) > 1 and self.day < self.max_days:
            return
        order = sorted(alive, key=lambda f: (-len(self.owned(f.id)), -f.value, f.id))
        for rank, faction in enumerate(order, 1):
            faction.rank = rank
        unified = len(alive) == 1
        if not order:                   # 最後幾國同一天全數滅亡（例如一揆），由名次最前者勝出
            order = sorted(self.factions.values(), key=lambda f: f.rank)
        winner = order[0]
        reason = f"{winner.name}統一天下" if unified else (
            f"{self.max_days} 天期滿，{winner.name}以 {len(self.owned(winner.id))} 城居首")
        self.result = {"winner": winner.id, "unified": unified, "days": self.day, "reason": reason}
        self.event("end", reason, [winner.id], faction=winner.id)

    # ---------------------------------------------------------------- 紀錄
    HISTORY = ("cities", "soldiers", "gold", "income", "value", "rice", "farm", "study", "techs", "power", "ships",
               "prestige")

    def news(self, key, content):
        """內容與上次寫進回放的相同時回傳 0，讓回放只記變動。"""
        if self.drawn.get(key) == content:
            return 0
        self.drawn[key] = content
        return content

    def record(self):
        owned, income, farm = self.domains()
        for fid, faction in self.factions.items():
            if faction.alive or faction.fallen_day == self.day:
                self.history[fid].append([
                    len(owned[fid]), faction.soldiers, faction.gold, income[fid], round(faction.value), round(faction.rice),
                    farm[fid], round(self.study(faction, owned[fid]), 1), len(faction.techs), round(sum([a.power for a in faction.armies])),
                    sum(faction.ships.values()) + sum([sum(a.ships.values()) for a in faction.armies]), round(faction.prestige)])
        cities = {}
        for city in self.cities.values():
            detail = self.news(city.id, [
                round(city.defense), city.max_defense, round(city.loyalty), city.income, city.farm, city.recruit,
                round(city.stores), city.buildings[:], city.project and city.project[:], round(city.dam, 2)])
            if detail:
                cities[city.id] = detail
        climate = self.climate
        self.frames.append({
            "day": self.day, "weather": dict(climate.weather), "temperature": dict(climate.temperature),
            "snow": {r: round(d) for r, d in climate.snow.items()}, "swell": {r: round(d) for r, d in climate.swell.items()},
            "owners": [c.owner for c in self.cities.values()], "cities": cities,
            "armies": [self.record_army(a) for f in self.factions.values() for a in f.armies],
            "realm": {fid: note for fid, f in self.factions.items() if f.alive and (note := self.news(
                (fid, "realm"), [f.tax, dict(f.ships), {o: [p["kind"], p["until"]] for o, p in f.pacts.items()}, f.queue[:3]]))},
            "events": [{"type": e["type"], "text": e["text"], "city": e.get("city"), "road": e.get("road"),
                        "who": [f for f in self.factions if f in e["involved"]], "by": e.get("faction"),
                        "from": e.get("from"), "tech": e.get("tech"), "act": e.get("act"), "fake": e.get("fake", False)}
                       for e in self.day_events if not e.get("private") or e["type"] in SECRETS],
            "battles": self.day_battles,
        })

    def record_army(self, a):
        """[部隊 id, 位置, 狀態, 人數, 兵糧, 戰力, 基本資料或 0, 小隊或 0]；後兩項只在改變時才寫。

        狀態是位元相加：1 敗退、2 海上、4 隱蔽。
        """
        place = a.city or [a.road["from"], a.road["to"], round(a.road["done"] / a.road["length"], 2)]
        leader = a.leader and [a.leader.kind, a.leader.name, a.leader.level]
        head = [a.name, a.formation, a.pace, a.siege_mode, leader, a.max_food, a.destination, dict(a.ships), a.hired,
                round(a.siege()), round(a.speed, 1), list(a.record.values()), round(a.works, 2)]
        return [a.id, place, a.retreating + 2 * a.at_sea + 4 * self.hidden(a), a.soldiers, a.food, round(a.power),
                self.news((a.id, "head"), head), self.news((a.id, "squads"), [s.brief() for s in a.squads])]

    def replay(self):
        for cid, city in self.cities.items():
            self.world["cities"][cid].update(port=city.port, slots=city.slots)
        return {
            "map": self.world, "seed": self.seed, "result": self.result, "max_days": self.max_days,
            "factions": {f.id: {"name": f.name, "author": f.author, "home": f.origin, "rank": f.rank, "doctrine": f.doctrine,
                                "techs": f.techs, "fallen_day": f.fallen_day, "fallen_by": f.fallen_by, "stats": f.stats,
                                "history": self.history[f.id]} for f in self.factions.values()},
            "frames": self.frames, "insight": self.insight,
        }

