"""一場天下爭霸：每日流程、玩家指令、視野、行軍、遭遇、攻城、補給、滅國與統一。"""
from __future__ import annotations

import copy
import marshal
import math
import random

from . import catalog
from .battle import Battle, Lazy
from .catalog import FORMATIONS, GEARS, RULES, UNITS, WEAPONS, WEATHER
from .model import (ROWS, City, Faction, RuleError, Squad, afford, as_int, check_loadout, lookup, muster, parse_army,
                    parse_squad, short, total_price, unit_price)
from .sandbox import call_many
from .worker import expand
from .worldmap import CITIES_PER_FACTION, TRAITS, load_map, pick_homes, routes

MAX_ORDERS = 500
STANCES = ("attack", "hold", "avoid")
SEEN_EVENTS = 60                # 每天最多回報給玩家的事件數


def condense(issues):
    """合併每天重複的相同問題，例如「第 3 天起共 20 次：...」。"""
    groups = {}
    for issue in issues:
        day, _, text = issue.partition("：")
        groups.setdefault(text, []).append(day)
    return [f"{days[0]}：{text}" if len(days) == 1 else f"{days[0]}起共 {len(days)} 次：{text}"
            for text, days in groups.items()]


class Survey:
    """某一刻全國城池的公開狀態，各國共用；同時記下與前一份的差別。"""

    def __init__(self, cities, before=None):
        self.now = {c.id: (c.owner, round(c.defense, 1), c.recruit_left) for c in cities.values()}
        self.serial = before.serial + 1 if before else 0
        # 600 與 600.0 相等，但玩家印出來會不同，所以連型別一起比
        self.changed = {cid for cid, row in self.now.items() if row != before.now[cid]
                        or type(row[1]) is not type(before.now[cid][1])} if before else set(self.now)


class Sight:
    """某國眼中的全國城池。給本機玩家用 full()；獨立行程的玩家記得上次的內容，用 since() 只傳變動。"""

    def __init__(self, survey, fid, seen, order):
        self.survey, self.fid, self.seen, self.order = survey, fid, seen, order

    def row(self, cid):
        owner, defense, recruit_left = self.survey.now[cid]
        return cid, relation(self.fid, owner), defense, recruit_left, cid in self.seen

    def full(self):
        return {cid: {"owner": owner, "defense": defense, "recruit_left": recruit_left, "visible": visible}
                for cid, owner, defense, recruit_left, visible in map(self.row, self.order)}

    def since(self, last):
        """last：對方記得的上一份 Sight；沒有或不是前一次的就傳全部。"""
        if last is None or last.survey.serial + 1 != self.survey.serial:
            return [self.row(cid) for cid in self.order]
        return [self.row(cid) for cid in self.survey.changed | (self.seen ^ last.seen)]


def relation(fid, owner):
    return "neutral" if owner is None else "me" if owner == fid else owner


class Match:
    def __init__(self, players, seed=0, map_id="japan", homes=None, max_days=None):
        """players：玩家物件的 list，需有 name、author、has（函式名）、setup(static)、call（函式名, 參數）->（結果, 錯誤）。

        homes：依玩家順序指定居城；省略時自動挑選並隨機分配。
        """
        self.rng = random.Random(seed)
        self.seed = seed
        self.max_days = max_days or RULES["max_days"]
        self.world = load_map(map_id)
        limit = len(self.world["cities"]) // CITIES_PER_FACTION
        if not 2 <= len(players) <= limit:
            raise ValueError(f"{self.world['name']}需要 2~{limit} 位玩家，目前 {len(players)} 位")
        self.cities = {cid: City(cid, data) for cid, data in self.world["cities"].items()}
        for a, b, length, _ in self.world["roads"]:
            self.cities[a].neighbors[b] = length
            self.cities[b].neighbors[a] = length
        self.distance, self.step = routes(map_id)
        self.reach = {}         # 視野快取：{（城, 半徑）: 半徑內的城池}
        self.sighted = {}       # 視野快取：{國家: （觀測點, 看得見的城池）}
        self.survey = None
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
        self.weather = self.roll_weather()
        self.forecast = self.roll_weather()
        self.result = None
        self.fought = set()
        self.garrison = {}
        self.issues = {fid: [] for fid in self.factions}      # 給主辦者與玩家看的完整問題清單
        self.day_events, self.day_battles = [], []
        self.frames = []
        self.history = {fid: [] for fid in self.factions}     # 每日 [城, 兵, 金, 收入, 小隊價值]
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

    def roll_weather(self):
        return self.rng.choices(list(WEATHER), [w["weight"] for w in WEATHER.values()])[0]

    def problem(self, fid, text, detail=""):
        """detail 只給玩家程式看；戰報用不含編號的 text，同類問題才能合併。"""
        self.issues[fid].append(f"第 {self.day} 天：{text}")
        errors = self.factions[fid].errors
        if len(errors) < 30:
            errors.append(f"{text}（{detail}）" if detail else text)

    def event(self, kind, text, involved=(), **data):
        """紀錄事件。involved 是當事國；其他國家要看得到該城才會得知。"""
        self.day_events.append(dict(type=kind, text=text, involved=set(involved), **data))

    def locate(self):
        """重建「哪座城裡有哪些國家的部隊」。"""
        self.garrison = {}
        for faction in self.factions.values():
            for army in faction.armies:
                if army.city:
                    self.garrison.setdefault(army.city, {}).setdefault(faction.id, []).append(army)

    def armies_in(self, city, fid):
        return self.garrison.get(city, {}).get(fid, [])

    def strangers(self, city, fid):
        """城內是否有其他國家的部隊。"""
        present = self.garrison.get(city)
        return bool(present) and (len(present) > 1 or fid not in present)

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

    # ---------------------------------------------------------------- 視野
    def around(self, city, radius):
        """某城 radius 步以內的所有城池（含自己）。"""
        found = self.reach.get((city, radius))
        if found is None:
            found = ring = {city}
            for _ in range(radius):
                ring = {n for c in ring for n in self.cities[c].neighbors}
                found = found | ring
            self.reach[city, radius] = found
        return found

    def vision(self, faction, owned=None):
        """看得見的城池。owned：該國的城池 id，省略時現查。"""
        if owned is None:
            owned = [c.id for c in self.cities.values() if c.owner == faction.id]
        spots = {(cid, 1) for cid in owned}
        for army in faction.armies:
            reach = 1 + max([s.fx.get("army_scout", 0) for s in army.squads], default=0)
            if army.city:
                spots.add((army.city, reach))
            else:
                spots.add((army.road["from"], reach - 1))
                spots.add((army.road["to"], reach - 1))
        before = self.sighted.get(faction.id)
        if before and before[0] == spots:       # 日終與隔天早上看到的通常一樣
            return before[1]
        seen = set().union(*[self.around(city, radius) for city, radius in spots])
        self.sighted[faction.id] = spots, seen
        return seen

    def sightings(self):
        """列出每支部隊會在哪裡被看見：[（國家, 地點, 地點, 部隊 id）]，以及 {國家: 直接看穿的隱密部隊}。

        隱密部隊只有城主與同城的國家看得見，在路上則完全看不見，所以地點改記成部隊自己的 id。
        """
        rows, exposed = [], {}
        for faction in self.factions.values():
            for army in faction.armies:
                if not army.stealth:
                    spots = (army.city, army.city) if army.city else (army.road["from"], army.road["to"])
                    rows.append((faction.id, *spots, army.id))
                elif army.city:
                    for fid in {self.cities[army.city].owner, *self.garrison.get(army.city, ())}:
                        exposed.setdefault(fid, set()).add(army.id)
                    rows.append((faction.id, army.id, army.id, army.id))
        return rows, exposed

    # ---------------------------------------------------------------- 給玩家的狀態
    def pack_static(self):
        """整場不變、各國共用的地圖資料；由 worker.expand() 依各國的城池順序展開。"""
        names = list(self.cities)
        return {"names": names, "distance": [[self.distance[a][b] for b in names] for a in names],
                "cities": {c.id: {
                    "id": c.id, "name": c.name, "region": c.region, "x": c.x, "y": c.y, "terrain": c.terrain,
                    "trait": c.trait, "income": c.income, "max_defense": c.max_defense, "recruit": c.recruit,
                    "neighbors": c.neighbors} for c in self.cities.values()}}

    def packed(self, fid):
        """玩家是否接受精簡格式（獨立行程）；格式由 worker.Atlas 還原。"""
        return getattr(self.players[fid], "packed", False)

    def sight(self, fid, seen):
        """城池狀態：精簡格式給 Sight（傳送時只送變動），否則直接給完整內容。"""
        sight = Sight(self.survey, fid, seen, self.order[fid])
        return sight if self.packed(fid) else sight.full()

    def domains(self):
        """一次掃過全國，回傳（{國家: [城池 id]}, {國家: 每日收入}）；城內有他國部隊時沒有收入。"""
        owned, income = {fid: [] for fid in self.factions}, dict.fromkeys(self.factions, 0)
        for city in self.cities.values():
            owner = city.owner
            if owner:
                owned[owner].append(city.id)
                if not self.strangers(city.id, owner):
                    income[owner] += city.income
        return owned, income

    def income(self, fid):
        return self.domains()[1][fid]

    @staticmethod
    def upkeep(faction):
        """每日軍餉：全軍（含裝備）原價的固定比例。"""
        return round(faction.value * RULES["upkeep"])

    def nations(self, owned):
        """各國的公開資料；玩家收到的 factions 不含自己。"""
        return {f.id: {"name": f.name, "alive": f.alive, "cities": len(owned[f.id])} for f in self.factions.values()}

    def me(self, faction, cities, income):
        return {"id": faction.id, "name": faction.name, "gold": faction.gold, "income": income,
                "upkeep": self.upkeep(faction), "home": faction.home, "cities": cities, "soldiers": faction.soldiers}

    def build_state(self, fid):
        owned, income = self.domains()
        self.survey = self.survey or Survey(self.cities)
        return {
            "me": self.me(self.factions[fid], len(owned[fid]), income[fid]), "gold": RULES["start_gold"],
            "factions": {f: info for f, info in self.nations(owned).items() if f != fid},
            "max_days": self.max_days, "rules": copy.deepcopy(RULES),
            "catalog": {"units": UNITS, "weapons": WEAPONS, "armors": catalog.ARMORS, "gears": GEARS,
                        "formations": FORMATIONS, "weather": WEATHER, "terrain": catalog.TERRAIN},
            "cities": self.sight(fid, set(self.cities)),
        }

    def command_states(self, alive):
        """各國當天的 state；共用的部分只算一次，每國的部分輪到時才算。"""
        views = {a.id: a.view() for f in alive for a in f.armies}
        rows, exposed = self.sightings()
        owned, income = self.domains()
        nations = self.nations(owned)
        errors = {f.id: f.errors for f in alive}
        if any([self.packed(f.id) for f in alive]):     # 每份資料只序列化一次，所有看得到的國家共用
            blobs, all_nations = {aid: marshal.dumps(view) for aid, view in views.items()}, marshal.dumps(nations)
        self.survey = Survey(self.cities, self.survey)

        def make(fid):
            me = self.factions[fid]
            seen = self.vision(me, owned[fid])
            spots = seen | exposed[fid] if fid in exposed else seen
            foes = [(side, aid) for side, a, b, aid in rows if (a in spots or b in spots) and side != fid]
            if self.packed(fid):
                factions, mine = all_nations, [blobs[a.id] for a in me.armies]
                foes = [(side, blobs[aid]) for side, aid in foes]
            else:
                factions, mine = {f: info for f, info in nations.items() if f != fid}, [views[a.id] for a in me.armies]
                foes = [dict(views[aid], faction=side) for side, aid in foes]
            return {
                "day": self.day, "max_days": self.max_days, "weather": self.weather, "forecast": self.forecast,
                "me": self.me(me, len(owned[fid]), income[fid]), "factions": factions,
                "cities": self.sight(fid, seen), "my_armies": mine, "enemy_armies": foes,
                "events": me.events, "errors": errors[fid],
            }
        return Lazy([f.id for f in alive], make)

    def events_for(self, faction, seen):
        """把當日事件轉成玩家視角；只包含與自己有關、或發生在視野內的事，滅國消息人人皆知。"""
        result = []
        for item in self.day_events:
            mine = faction.id in item["involved"]
            if not (mine or item["type"] in ("eliminated", "end") or (item.get("city") in seen and not item.get("private"))):
                continue
            view = {k: v for k, v in item.items() if k not in ("involved", "private")}
            view["mine"] = mine
            for key in ("faction", "by", "from"):
                if view.get(key) == faction.id:
                    view[key] = "me"
            if "winners" in view:
                view["winners"] = ["me" if f == faction.id else f for f in view["winners"]]
                view["sides"] = {"me" if f == faction.id else f: s for f, s in view["sides"].items()}
            result.append(view)
        return sorted(result, key=lambda e: not e["mine"])[:SEEN_EVENTS]

    # ---------------------------------------------------------------- 比賽流程
    def play(self):
        builds = self.ask("build", Lazy([f.id for f in self.alive()], self.build_state))
        for faction in self.alive():
            if faction.id in builds:
                for note in muster(faction, builds[faction.id]):
                    self.problem(faction.id, f"編成：{note}")
        self.locate()
        self.record()
        while self.result is None:
            self.play_day()
        return self.result

    def play_day(self):
        self.day += 1
        self.fought = set()
        self.day_events, self.day_battles = [], []
        alive = self.alive()
        for faction in alive:
            for army in faction.armies:
                army.moved = False

        # 1. 各國同時下令
        states = self.command_states(alive)
        for faction in alive:
            faction.errors = []
        orders = self.ask("command", states)
        for faction in alive:
            self.apply_orders(faction, orders.get(faction.id))
        # 2. 行軍  3. 遭遇與會戰  4. 攻城  5. 日終結算
        self.locate()
        for faction in alive:
            for army in faction.armies:
                self.march(army)
        self.locate()
        busy = [self.cities[cid] for cid in self.cities if cid in self.garrison]
        self.rng.shuffle(busy)          # 避免結算順序偏袒某一方
        for city in busy:
            self.encounter(city)
        for city in busy:
            self.besiege(city)
        self.end_of_day()
        self.fall_of_nations()
        self.judge()
        owned = self.domains()[0]
        for faction in self.alive():
            faction.events = self.events_for(faction, self.vision(faction, owned[faction.id]))
        self.record()
        self.weather, self.forecast = self.forecast, self.roll_weather()

    # ---------------------------------------------------------------- 指令
    def apply_orders(self, faction, orders):
        if orders is None:
            return
        if not isinstance(orders, list):
            self.problem(faction.id, f"command() 必須回傳 list，收到 {short(orders)}")
            return
        if len(orders) > MAX_ORDERS:
            self.problem(faction.id, f"每天最多 {MAX_ORDERS} 個指令，多出的已忽略")
        handlers = {
            "move": self.order_move, "formation": self.order_formation, "row": self.order_row,
            "recruit": self.order_recruit, "reinforce": self.order_reinforce, "raise": self.order_raise,
            "equip": self.order_equip, "transfer": self.order_transfer, "merge": self.order_merge,
        }
        for order in orders[:MAX_ORDERS]:
            try:
                if not isinstance(order, dict):
                    raise RuleError("指令必須是 dict")
                kind = order.get("type")
                if kind not in list(handlers):
                    raise RuleError(f"指令類型 {short(kind)} 不存在，可用：{', '.join(handlers)}")
                handlers[kind](faction, order)
            except RuleError as err:
                kind = order.get("type") if isinstance(order, dict) else None
                self.problem(faction.id, f"指令 {short(kind) if kind not in list(handlers) else kind} 被拒絕：{err}", short(order))
        self.sweep(faction)

    def order_move(self, faction, order):
        army = faction.army(order.get("army"))
        target = lookup(self.cities, order.get("to"), "目的地 to")
        if army.retreating:
            raise RuleError("部隊正在敗退，抵達前無法指揮")
        if army.city:
            army.destination = None if target == army.city else target
            return
        road = army.road
        ahead = road["length"] - road["done"] + self.distance[road["to"]][target]
        back = road["done"] + self.distance[road["from"]][target]
        if back < ahead:
            army.road = {"from": road["to"], "to": road["from"],
                         "done": road["length"] - road["done"], "length": road["length"]}
        army.destination = target

    def order_formation(self, faction, order):
        army = faction.army(order.get("army"))
        army.formation = lookup(FORMATIONS, order.get("formation"), "陣形 formation")

    def order_row(self, faction, order):
        _, squad = faction.squad(order.get("squad"))
        if order.get("row") not in ROWS:
            raise RuleError("row 必須是 front 或 rear")
        squad.row = order["row"]

    def supply_city(self, faction, cid):
        """可徵募、補員、換裝的城池：我方城池且城內沒有他國部隊。"""
        if cid is None:
            raise RuleError("部隊必須停在我方城池內")
        city = self.cities[cid]
        if city.owner != faction.id:
            raise RuleError("所在城池不屬於我方")
        if self.strangers(cid, faction.id):
            raise RuleError("城內有他國部隊，無法徵募或換裝")
        return city

    def purchase(self, faction, city, specs):
        """付款徵兵；超出資金或徵兵上限時自動減員，一個都買不到才算失敗。"""
        bought, notes = afford(faction, specs, city.trait, city.recruit_left)
        if not bought:
            raise RuleError("；".join(notes) or "沒有可徵募的小隊")
        city.recruit_left -= sum(s["soldiers"] for s in bought)
        return bought

    def order_recruit(self, faction, order):
        army = faction.army(order.get("army"))
        city = self.supply_city(faction, army.city)
        spec = parse_squad(order.get("squad"))
        key = (spec["unit"], spec["weapon"], spec["armor"], spec["gear"], spec["row"])
        if len(army.squads) >= RULES["max_squads"] and all(s.loadout != key for s in army.squads):
            raise RuleError(f"部隊已有 {RULES['max_squads']} 支小隊")
        for item in self.purchase(faction, city, [spec]):
            army.add(item)

    def order_reinforce(self, faction, order):
        army, squad = faction.squad(order.get("squad"))
        city = self.supply_city(faction, army.city)
        amount = as_int(order.get("soldiers"), "人數 soldiers")
        if amount < 1:
            raise RuleError("補員人數必須大於 0")
        amount = min(amount, city.recruit_left)
        if amount < 1:
            raise RuleError("該城今日徵兵上限已用完")
        # 小額補員不受最少人數限制
        price = unit_price(squad.unit, squad.weapon, squad.armor, squad.gear, city.trait)
        amount = min(amount, int(faction.gold / price + 1e-9))
        if amount < 1:
            raise RuleError("資金不足")
        cost = min(faction.gold, total_price(price, amount))
        faction.gold -= cost
        faction.stats["spent"] += cost
        faction.stats["raised"] += amount
        city.recruit_left -= amount
        squad.absorb(amount, squad.max_morale)

    def order_raise(self, faction, order):
        city = self.supply_city(faction, lookup(self.cities, order.get("city", faction.home), "城池 city"))
        if len(faction.armies) >= RULES["max_armies"]:
            raise RuleError(f"部隊數已達上限 {RULES['max_armies']}，請先用 merge 合併")
        name, formation, specs, notes = parse_army(order)
        if notes:
            raise RuleError("；".join(notes))
        bought = self.purchase(faction, city, specs)
        army = faction.new_army(name, formation, city.id)
        for spec in bought:
            army.add(spec)
        army.food = army.max_food
        self.garrison.setdefault(city.id, {}).setdefault(faction.id, []).append(army)

    def order_equip(self, faction, order):
        army, squad = faction.squad(order.get("squad"))
        self.supply_city(faction, army.city)
        new = {"weapon": order.get("weapon", squad.weapon), "armor": order.get("armor", squad.armor),
               "gear": order.get("gear", squad.gear)}
        tables = {"weapon": WEAPONS, "armor": catalog.ARMORS, "gear": GEARS}
        price = 0.0
        for slot, item in new.items():
            lookup(tables[slot], item, slot)
            old = getattr(squad, slot)
            if item != old:
                price += tables[slot][item]["cost"] - tables[slot][old]["cost"] * RULES["equip_refund"]
        check_loadout(squad.unit, **new)
        cost = total_price(max(0.0, price), squad.soldiers)
        if cost > faction.gold:
            raise RuleError("資金不足以換裝")
        faction.gold -= cost
        faction.stats["spent"] += cost
        squad.weapon, squad.armor, squad.gear = new["weapon"], new["armor"], new["gear"]
        squad.refresh()
        squad.morale = min(squad.morale, squad.max_morale)

    def order_transfer(self, faction, order):
        """小隊改編：to 為同城的我方部隊 id，或 "new" 另立新部隊；可用 soldiers 只分出一部分人。"""
        source, squad = faction.squad(order.get("squad"))
        if not source.city:
            raise RuleError("行軍途中無法改編")
        amount = squad.soldiers
        if order.get("soldiers") is not None:
            amount = min(amount, as_int(order["soldiers"], "人數 soldiers"))
            if amount < RULES["squad_min"] or 0 < squad.soldiers - amount < RULES["squad_min"]:
                raise RuleError(f"分出與留下的人數都至少要 {RULES['squad_min']} 人")
        fresh = order.get("to") == "new"
        target = None if fresh else faction.army(order.get("to"))
        if target is source:
            raise RuleError("小隊已在該部隊")
        if target and target.city != source.city:
            raise RuleError("兩支部隊必須在同一座城")
        if fresh and amount == squad.soldiers and len(source.squads) == 1:
            raise RuleError("部隊只有這一支小隊，不需要另立新部隊")
        moving = Squad("", squad.unit, squad.weapon, squad.armor, squad.gear, amount, squad.row)
        moving.morale = squad.morale
        if fresh:
            target = faction.new_army(order.get("name"), source.formation, source.city)
            target.food = source.food
            self.garrison.setdefault(source.city, {}).setdefault(faction.id, []).append(target)
        target.take_in(moving)
        target.food = min(target.food, source.food)
        squad.soldiers -= amount
        if not squad.soldiers:
            source.squads.remove(squad)

    def order_merge(self, faction, order):
        """整支部隊併入同城的另一支部隊；相同裝備的小隊自動合併。"""
        source, target = faction.army(order.get("army")), faction.army(order.get("to"))
        if source is target:
            raise RuleError("不能併入自己")
        if not source.city or source.city != target.city:
            raise RuleError("兩支部隊必須在同一座城")
        loadouts = {s.loadout for s in target.squads} | {s.loadout for s in source.squads}
        if len(loadouts) > RULES["max_squads"]:
            raise RuleError(f"合併後會超過 {RULES['max_squads']} 支小隊")
        for squad in source.squads:
            target.take_in(squad)
        target.food = min(target.food, source.food)
        source.squads = []

    # ---------------------------------------------------------------- 行軍
    def march(self, army):
        points = army.speed
        while points > 0:
            if army.city:
                if not army.destination or army.destination == army.city:
                    return
                nxt = self.step[army.city][army.destination]
                army.road = {"from": army.city, "to": nxt, "done": 0,
                             "length": self.cities[army.city].neighbors[nxt]}
                army.city = None
            army.moved = True
            left = army.road["length"] - army.road["done"]
            if points < left:
                army.road["done"] += points
                return
            points -= left
            army.city, army.road = army.road["to"], None
            retreated, army.retreating = army.retreating, False
            if army.destination == army.city:
                army.destination = None
            # 只有在沒有他國部隊的我方城池可以不停留、直接通過
            if retreated or self.cities[army.city].owner != army.side or self.strangers(army.city, army.side):
                return

    def withdraw(self, army, routed):
        """離開目前城池，往最安全的鄰城撤退；無路可退則全滅。"""
        here = self.cities[army.city]
        options = [c for c in here.neighbors if not self.strangers(c, army.side)]
        self.garrison[army.city][army.side].remove(army)
        if not self.garrison[army.city][army.side]:
            del self.garrison[army.city][army.side]
        if not options:
            self.factions[army.side].stats["lost"] += army.soldiers
            self.event("destroyed", f"{self.name(army.side)}「{army.name}」在{here.name}無路可退，"
                       f"{army.soldiers} 人全軍覆沒", [army.side], faction=army.side, army=army.id, city=army.city)
            army.squads = []
            return
        rank = {army.side: 0, None: 1}
        goal = min(options, key=lambda c: (rank.get(self.cities[c].owner, 2), here.neighbors[c], c))
        army.road = {"from": army.city, "to": goal, "done": 0, "length": here.neighbors[goal]}
        army.city = None
        army.destination = goal
        army.retreating = routed
        army.moved = True

    # ---------------------------------------------------------------- 遭遇
    def encounter(self, city):
        present = self.garrison.get(city.id, {})
        if len(present) < 2:
            return
        sides = [fid for fid in self.factions if fid in present]
        power = {fid: round(sum(a.power for a in present[fid]), 1) for fid in sides}

        views = {fid: [a.view() for a in present[fid]] for fid in sides}

        def state_for(fid):
            return {
                "day": self.day, "weather": self.weather, "city_id": city.id,
                "defending": city.owner == fid,
                "city": {"owner": relation(fid, city.owner), "defense": round(city.defense, 1),
                         "recruit_left": city.recruit_left, "visible": True, "id": city.id, "name": city.name,
                         "terrain": city.terrain, "max_defense": city.max_defense, "income": city.income,
                         "trait": city.trait},
                "my_armies": views[fid],
                "enemy_armies": [dict(view, faction=o) for o in sides if o != fid for view in views[o]],
                "my_power": power[fid], "enemy_power": round(sum([power[o] for o in sides if o != fid]), 1),
                "powers": {o: power[o] for o in sides if o != fid},
            }
        answers = self.ask("engage", Lazy(sides, state_for))
        stance = {fid: self.stances(fid, answers.get(fid), power, sides) for fid in sides}
        if all(s != "attack" for row in stance.values() for s in row.values()):
            self.event("standoff", f"{'、'.join(map(self.name, sides))}在{city.name}對峙", sides, city=city.id)
            return

        def hostile(a, b):
            return stance[a][b] == "attack" or stance[b][a] == "attack"

        for fid in sides:
            chasers = [o for o in sides if o != fid and o in present and stance[o][fid] == "attack"]
            if chasers and "attack" not in stance[fid].values() and all(stance[fid][o] == "avoid" for o in chasers):
                self.evade(fid, chasers, present, city)
        # 敵對關係連在一起的國家打同一場會戰；彼此沒有敵意的國家不會互打
        rest = [fid for fid in sides if present.get(fid)]
        while rest:
            group, todo = [], [rest.pop(0)]
            while todo:
                fid = todo.pop()
                group.append(fid)
                linked = [o for o in rest if hostile(fid, o)]
                rest = [o for o in rest if o not in linked]
                todo += linked
            if len(group) > 1:
                group.sort(key=sides.index)
                self.fight(city, {fid: present[fid] for fid in group},
                           {a: {b for b in group if b != a and hostile(a, b)} for a in group})

    def stances(self, fid, answer, power, sides):
        """解讀 engage() 的回傳：一個字串套用到所有對手，或用 dict 分別指定。"""
        def default(other):
            return "attack" if power[fid] >= power[other] * 0.9 else "hold"

        def read(value, other):
            if isinstance(value, bool):
                value = "attack" if value else "hold"
            if isinstance(value, str) and value in STANCES:
                return value
            if value is not None:
                self.problem(fid, f"engage() 必須回傳 {' / '.join(STANCES)}，收到 {short(value)}")
            return default(other)

        table = answer if isinstance(answer, dict) else {"all": answer}
        return {o: read(table.get(o, table.get("all")), o) for o in sides if o != fid}

    def evade(self, fid, chasers, present, city):
        rule = RULES["evade"]
        pace = max(a.speed for o in chasers for a in present[o])
        for army in list(present[fid]):
            chance = rule["base"] + rule["speed"] * (army.speed - pace)
            chance += rule["stealth"] if army.stealth else 0
            chance += rule["fog"] if self.weather == "fog" else 0
            free = any(not self.strangers(c, fid) for c in city.neighbors)
            if free and self.rng.random() < min(rule["max"], max(rule["min"], chance)):
                self.event("evaded", f"{self.name(fid)}「{army.name}」在{city.name}成功避戰", [fid, *chasers],
                           faction=fid, army=army.id, city=city.id)
                self.withdraw(army, routed=False)
            else:
                self.event("caught", f"{self.name(fid)}「{army.name}」在{city.name}避戰失敗", [fid, *chasers],
                           faction=fid, army=army.id, city=city.id)

    def fight(self, city, armies, hostile):
        armies = {fid: list(group) for fid, group in armies.items()}
        battle = Battle(city, armies, hostile, self.weather, self.rng,
                        ask=lambda states: self.ask("battle", Lazy(states, lambda f: dict(states[f], day=self.day))),
                        note=self.problem)
        report = battle.run()
        sides = report["sides"]
        for fid, side in sides.items():
            stats = self.factions[fid].stats
            stats["lost"] += side["before"] - side["after"]
            stats["killed"] += side["kills"]
            stats[{"win": "wins", "lose": "losses"}.get(side["result"], "draws")] += 1
            self.fought.update(a.id for a in armies[fid])
        winners = [f for f, s in sides.items() if s["result"] == "win"]
        losers = [f for f, s in sides.items() if s["result"] == "lose"]
        count = "，".join(f"{self.name(f)} {s['before']}→{s['after']}" for f, s in sides.items())
        if winners:
            head = f"{'、'.join(map(self.name, winners))}擊敗{'、'.join(map(self.name, losers)) or '敵軍'}"
        else:
            head = "同歸於盡" if any(s["result"] == "collapse" for s in sides.values()) else "未分勝負"
        text = f"{city.name}之戰：{head}（{count}）"
        self.event("battle", text, sides, city=city.id, winners=winners,
                   sides={f: {"before": s["before"], "after": s["after"], "result": s["result"]} for f, s in sides.items()})
        self.day_battles.append(dict(report, city=city.id, day=self.day, weather=self.weather, owner=city.owner,
                                     defense=round(city.defense), text=text,
                                     formations={a.id: a.formation for g in armies.values() for a in g}))
        for fid, side in sides.items():
            for army in armies[fid]:
                army.squads = [s for s in army.squads if s.soldiers >= 5]
            # 敗者撤離；同歸於盡時由城主留守，其餘撤離
            if side["result"] == "lose" or (side["result"] == "collapse" and city.owner != fid):
                for army in armies[fid]:
                    if army.squads:
                        self.withdraw(army, routed=True)
            self.sweep(self.factions[fid])
        self.locate()

    @staticmethod
    def sweep(faction):
        """移除人數過少的小隊與空部隊。"""
        for army in faction.armies:
            army.squads = [s for s in army.squads if s.soldiers >= 5]
        faction.armies = [a for a in faction.armies if a.squads]

    # ---------------------------------------------------------------- 攻城
    def besiege(self, city):
        """城主沒有部隊在城內時，其他國家的部隊自動攻城；多國同時攻城由當日出力最多者佔領。"""
        present = self.garrison.get(city.id, {})
        if not present or city.owner in present:
            return
        effort = {}
        for fid, armies in present.items():
            power = sum(a.siege for a in armies if a.id not in self.fought)
            if power > 0:
                effort[fid] = power
        if not effort:
            return
        city.defense -= sum(effort.values())
        names = "、".join(map(self.name, effort))
        involved = [*effort, *([city.owner] if city.owner else [])]
        if city.defense > 0:
            self.event("siege", f"{names}圍攻{city.name}，城防剩 {city.defense:.0f}", involved, city=city.id,
                       faction=max(effort, key=effort.get))
            return
        best = max(effort.values())
        victor = self.rng.choice([f for f, power in effort.items() if power == best])
        previous, loot = city.owner, 0
        if previous:                    # 國庫平均分散在各城：失去一座城就失去一份
            loot = self.factions[previous].gold // len(self.owned(previous))
            self.factions[previous].gold -= loot
            self.factions[victor].gold += loot
        city.owner = victor
        city.defense = city.max_defense * RULES["captured_defense"]
        city.recruit_left = 0
        self.factions[victor].stats["taken"] += 1
        if previous:
            self.factions[previous].stats["fallen"] += 1
            self.factions[previous].fallen_by = victor
        self.event("captured", f"{self.name(victor)}攻下{city.name}" + (f"（原屬{self.name(previous)}）" if previous else ""),
                   involved, city=city.id, faction=victor, **({"from": previous, "loot": loot} if previous else {}))

    # ---------------------------------------------------------------- 日終
    def end_of_day(self):
        income = self.domains()[1]
        for faction in self.alive():
            faction.gold += income[faction.id]
            due = self.upkeep(faction)
            unpaid = max(0, due - faction.gold) / due if due else 0
            faction.gold = max(0, faction.gold - due)
            if unpaid:
                self.event("unpaid", f"{faction.name}付不出軍餉（缺 {unpaid:.0%}），士兵逃散", [faction.id],
                           faction=faction.id, private=True)
            for army in faction.armies:
                if army.city and self.cities[army.city].owner == faction.id:
                    army.food = army.max_food
                    gain = TRAITS[self.cities[army.city].trait].get("rest", RULES["rest_home"])
                else:
                    army.food = max(0, min(army.food, army.max_food) - 1)
                    gain = RULES["rest_field"]
                if army.food == 0:
                    self.event("starving", f"{faction.name}「{army.name}」斷糧", [faction.id], faction=faction.id,
                               army=army.id, private=True)
                for squad in army.squads:
                    if unpaid:
                        gone = math.ceil(squad.soldiers * RULES["desertion"] * unpaid)
                        squad.soldiers -= gone
                        faction.stats["deserted"] += gone
                    if army.food == 0:
                        gone = max(1, int(squad.soldiers * RULES["starve_loss"]))
                        squad.soldiers -= gone
                        faction.stats["starved"] += gone
                        squad.morale = max(1.0, squad.morale - RULES["starve_morale"])
                    else:
                        squad.morale = min(squad.max_morale, squad.morale + gain)
            self.sweep(faction)
        self.locate()
        for city in self.cities.values():
            city.recruit_left = city.recruit
            if not self.strangers(city.id, city.owner):
                city.defense = min(city.max_defense, city.defense + city.max_defense * RULES["repair"])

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
        winner = order[0]
        reason = f"{winner.name}統一天下" if unified else (
            f"{self.max_days} 天期滿，{winner.name}以 {len(self.owned(winner.id))} 城居首")
        self.result = {"winner": winner.id, "unified": unified, "days": self.day, "reason": reason}
        self.event("end", reason, [winner.id], faction=winner.id)

    # ---------------------------------------------------------------- 紀錄
    def record(self):
        owned, income = self.domains()
        for fid, faction in self.factions.items():
            if faction.alive or faction.fallen_day == self.day:
                self.history[fid].append([len(owned[fid]), faction.soldiers, faction.gold, income[fid],
                                          round(faction.value)])
        self.frames.append({
            "day": self.day, "weather": self.weather,
            "owners": [c.owner for c in self.cities.values()],
            "armies": [[a.id, a.name, a.soldiers, a.city or [a.road["from"], a.road["to"],
                                                             round(a.road["done"] / a.road["length"], 2)],
                        int(a.retreating)] for f in self.factions.values() for a in f.armies],
            "events": [{"type": e["type"], "text": e["text"], "city": e.get("city"),
                        "who": [f for f in self.factions if f in e["involved"]], "by": e.get("faction"),
                        "from": e.get("from")}
                       for e in self.day_events if not e.get("private")],
            "battles": self.day_battles,
        })

    def replay(self):
        return {
            "map": self.world, "seed": self.seed, "result": self.result, "max_days": self.max_days,
            "factions": {f.id: {"name": f.name, "author": f.author, "home": f.home, "rank": f.rank,
                                "fallen_day": f.fallen_day, "fallen_by": f.fallen_by, "stats": f.stats,
                                "history": self.history[f.id]} for f in self.factions.values()},
            "frames": self.frames,
        }
