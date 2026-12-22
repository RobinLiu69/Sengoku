"""一場比賽：每日流程、玩家指令、視野、行軍、遭遇、攻城、補給與勝負。"""
from __future__ import annotations

import copy
import heapq
import random

from . import catalog
from .battle import SIDES, Battle, other
from .catalog import FORMATIONS, GEARS, RULES, UNITS, WEAPONS, WEATHER
from .model import (ROWS, City, Faction, RuleError, as_int, check_loadout, lookup, muster, parse_army, parse_squad,
                    short, total_price, unit_price)
from .worldmap import MAPS, TRAITS

SIDE_NAMES = {"west": "西軍", "east": "東軍"}
MAX_ORDERS = 200
STANCES = ("attack", "hold", "avoid")


def condense(issues):
    """合併每天重複的相同問題，例如「第 3 天起共 20 次：...」。"""
    groups = {}
    for issue in issues:
        day, _, text = issue.partition("：")
        groups.setdefault(text, []).append(day)
    return [f"{days[0]}：{text}" if len(days) == 1 else f"{days[0]}起共 {len(days)} 次：{text}"
            for text, days in groups.items()]


class Match:
    def __init__(self, west, east, seed=0, map_id="tokaido"):
        """west / east：玩家物件，需有 name、author、has（函式名）、call（函式名, 參數）->（結果, 錯誤）。"""
        self.players = {"west": west, "east": east}
        self.rng = random.Random(seed)
        self.seed = seed
        self.map_id = map_id
        self.map = MAPS[map_id]
        capitals = self.map["capitals"]
        self.cities = {}
        for cid, data in self.map["cities"].items():
            owner = next((side for side in SIDES if capitals[side] == cid), None)
            self.cities[cid] = City(cid, data, owner)
        for a, b, length in self.map["roads"]:
            self.cities[a].neighbors[b] = length
            self.cities[b].neighbors[a] = length
        self.distance, self.step = self.shortest_paths()
        # 給玩家的城池一律由近本城排到遠，讓「取第一個」這類寫法在東西軍都一樣
        self.order = {side: sorted(self.cities, key=lambda c: (self.distance[capitals[side]][c], self.cities[c].y))
                      for side in SIDES}
        self.distance_view = {side: {a: {b: self.distance[a][b] for b in self.order[side]} for a in self.order[side]}
                              for side in SIDES}
        self.factions = {side: Faction(side, self.players[side].name, self.players[side].author, capitals[side])
                         for side in SIDES}
        self.day = 0
        self.weather = self.roll_weather()
        self.forecast = self.roll_weather()
        self.result = None
        self.fought = set()
        self.issues = {side: [] for side in SIDES}      # 給主辦者與玩家看的完整問題清單
        self.day_events = []
        self.day_battles = []
        self.frames = []

    # ---------------------------------------------------------------- 工具
    def roll_weather(self):
        return self.rng.choices(list(WEATHER), [w["weight"] for w in WEATHER.values()])[0]

    def shortest_paths(self):
        distance, step = {}, {}
        for start in self.cities:
            dist, first = {start: 0}, {start: start}
            queue = [(0, start)]
            while queue:
                d, here = heapq.heappop(queue)
                if d > dist[here]:
                    continue
                for nxt, length in self.cities[here].neighbors.items():
                    if d + length < dist.get(nxt, 1e9):
                        dist[nxt] = d + length
                        first[nxt] = nxt if here == start else first[here]
                        heapq.heappush(queue, (d + length, nxt))
            distance[start], step[start] = dist, first
        return distance, step

    def problem(self, side, text):
        self.issues[side].append(f"第 {self.day} 天：{text}")
        errors = self.factions[side].errors
        if len(errors) < 30:
            errors.append(text)

    def event(self, kind, text, **data):
        """紀錄事件；data 內的 side 欄位在給玩家看時會轉成 me / enemy。"""
        self.day_events.append(dict(type=kind, text=text, **data))

    def armies_in(self, city, side):
        return [a for a in self.factions[side].armies if a.city == city and a.squads]

    def ask(self, side, fn, state):
        """呼叫玩家函式；玩家沒寫或出錯時回傳 None。"""
        player = self.players[side]
        if not player.has(fn):
            return None
        result, error = player.call(fn, state)
        if error:
            self.problem(side, f"{fn}() 執行失敗：{error}")
            return None
        return result

    # ---------------------------------------------------------------- 視野
    def vision(self, side):
        """回傳 （可見城池集合, 我軍所在城池集合）。"""
        seen = set()
        spots = [(c.id, 1) for c in self.cities.values() if c.owner == side]
        for army in self.factions[side].armies:
            reach = 1 + army.best("army_scout", 0, max)
            if army.city:
                spots.append((army.city, reach))
            else:
                spots.append((army.road["from"], reach - 1))
                spots.append((army.road["to"], reach - 1))
        for start, reach in spots:
            ring = {start}
            seen.add(start)
            for _ in range(reach):
                ring = {n for c in ring for n in self.cities[c].neighbors}
                seen |= ring
        return seen

    def can_see(self, side, army, seen):
        if army.city:
            if army.stealth:
                return self.cities[army.city].owner == side or bool(self.armies_in(army.city, side))
            return army.city in seen
        return not army.stealth and (army.road["from"] in seen or army.road["to"] in seen)

    # ---------------------------------------------------------------- 給玩家的狀態
    def relation(self, side, owner):
        return "neutral" if owner is None else "me" if owner == side else "enemy"

    def city_view(self, side, city, seen=None):
        return {
            "id": city.id, "name": city.name, "x": city.x, "y": city.y,
            "owner": self.relation(side, city.owner),
            "income": city.income, "defense": round(city.defense, 1), "max_defense": city.max_defense,
            "recruit_left": city.recruit_left, "terrain": city.terrain, "trait": city.trait,
            "is_capital": city.trait == "castle",
            "neighbors": {c: city.neighbors[c] for c in self.order[side] if c in city.neighbors},
            "visible": seen is None or city.id in seen,
        }

    def income(self, side):
        return sum(c.income for c in self.cities.values()
                   if c.owner == side and not self.armies_in(c.id, other(side)))

    def build_state(self, side):
        return {
            "side": side, "gold": RULES["start_gold"],
            "my_capital": self.factions[side].capital, "enemy_capital": self.factions[other(side)].capital,
            "rules": copy.deepcopy(RULES),
            "catalog": {"units": copy.deepcopy(UNITS), "weapons": copy.deepcopy(WEAPONS),
                        "armors": copy.deepcopy(catalog.ARMORS), "gears": copy.deepcopy(GEARS),
                        "formations": copy.deepcopy(FORMATIONS), "weather": copy.deepcopy(WEATHER),
                        "terrain": copy.deepcopy(catalog.TERRAIN)},
            "cities": {cid: self.city_view(side, self.cities[cid]) for cid in self.order[side]},
            "distance": self.distance_view[side],
        }

    def command_state(self, side):
        me, foe = self.factions[side], self.factions[other(side)]
        seen = self.vision(side)
        return {
            "day": self.day, "max_days": RULES["max_days"],
            "weather": self.weather, "forecast": self.forecast,
            "me": {"side": side, "name": me.name, "gold": me.gold, "income": self.income(side),
                   "capital": me.capital, "score": self.score(side)},
            "enemy": {"side": other(side), "name": foe.name, "capital": foe.capital},
            "cities": {cid: self.city_view(side, self.cities[cid], seen) for cid in self.order[side]},
            "distance": self.distance_view[side],
            "my_armies": [a.view() for a in me.armies],
            "enemy_armies": [a.view() for a in foe.armies if self.can_see(side, a, seen)],
            "events": me.events, "errors": me.errors,
        }

    def events_for(self, side):
        """把當日事件轉成玩家視角，看不見的遭遇不會出現（事件皆發生於雙方在場或城池易主）。"""
        result = []
        for item in self.day_events:
            if item.get("private") not in (None, side):
                continue
            item = {k: v for k, v in item.items() if k != "private"}
            for key in ("side", "winner"):
                if key in item:
                    item[key] = self.relation(side, item[key]) if item[key] else None
            result.append(item)
        return result

    # ---------------------------------------------------------------- 比賽流程
    def play(self):
        for side in SIDES:
            build = self.ask(side, "build", self.build_state(side))
            for note in muster(self.factions[side], build):
                self.problem(side, f"編成：{note}")
            self.factions[side].errors = list(self.factions[side].errors)
        self.record()
        while self.result is None:
            self.play_day()
        return self.result

    def play_day(self):
        self.day += 1
        self.fought = set()
        self.day_events, self.day_battles = [], []
        for faction in self.factions.values():
            for army in faction.armies:
                army.moved = False

        # 1. 雙方同時下令
        states = {side: self.command_state(side) for side in SIDES}
        for side in SIDES:
            self.factions[side].errors = []
        orders = {side: self.ask(side, "command", states[side]) for side in SIDES}
        for side in SIDES:
            self.apply_orders(side, orders[side])
        # 2. 行軍  3. 遭遇與會戰  4. 攻城  5. 日終結算
        for side in SIDES:
            for army in self.factions[side].armies:
                self.march(army)
        cities = list(self.cities.values())
        self.rng.shuffle(cities)        # 避免結算順序偏袒某一方
        for city in cities:
            self.encounter(city)
        for city in cities:
            self.besiege(city)
        self.end_of_day()
        self.judge()
        for side in SIDES:
            self.factions[side].events = self.events_for(side)
        self.record()
        self.weather, self.forecast = self.forecast, self.roll_weather()

    # ---------------------------------------------------------------- 指令
    def apply_orders(self, side, orders):
        if orders is None:
            return
        if not isinstance(orders, list):
            self.problem(side, f"command() 必須回傳 list，收到 {short(orders)}")
            return
        if len(orders) > MAX_ORDERS:
            self.problem(side, f"每天最多 {MAX_ORDERS} 個指令，多出的已忽略")
        handlers = {
            "move": self.order_move, "formation": self.order_formation, "row": self.order_row,
            "recruit": self.order_recruit, "reinforce": self.order_reinforce, "raise": self.order_raise,
            "equip": self.order_equip, "transfer": self.order_transfer,
        }
        for order in orders[:MAX_ORDERS]:
            try:
                if not isinstance(order, dict):
                    raise RuleError("指令必須是 dict")
                kind = order.get("type")
                if not isinstance(kind, str) or kind not in handlers:
                    raise RuleError(f"指令類型 {short(kind)} 不存在，可用：{', '.join(handlers)}")
                handlers[kind](self.factions[side], order)
            except RuleError as err:
                self.problem(side, f"指令 {short(order)} 被拒絕：{err}")
        self.sweep()

    def order_move(self, faction, order):
        army = faction.army(order.get("army"))
        target = lookup(self.cities, order.get("to"), "目的地 to")
        if army.retreating:
            raise RuleError(f"{army.id} 正在敗退，抵達前無法指揮")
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
        """可徵募、補員、換裝的城池：我方城池且城內沒有敵軍。"""
        if cid is None:
            raise RuleError("部隊必須停在我方城池內")
        city = self.cities[cid]
        if city.owner != faction.side:
            raise RuleError(f"{city.name}({cid})不是我方城池")
        if self.armies_in(cid, other(faction.side)):
            raise RuleError(f"{city.name}({cid})城內有敵軍，無法徵募")
        return city

    def pay(self, faction, city, items):
        """items: [（規格, 人數）]；檢查徵兵上限與資金後扣款。"""
        soldiers = sum(n for _, n in items)
        if soldiers > city.recruit_left:
            raise RuleError(f"{city.name} 今日剩餘徵兵上限 {city.recruit_left} 人，需要 {soldiers} 人")
        cost = sum(total_price(unit_price(s["unit"], s["weapon"], s["armor"], s["gear"], city.trait), n)
                   for s, n in items)
        if cost > faction.gold:
            raise RuleError(f"資金不足：需要 {cost}，現有 {faction.gold}")
        faction.gold -= cost
        city.recruit_left -= soldiers

    def order_recruit(self, faction, order):
        army = faction.army(order.get("army"))
        city = self.supply_city(faction, army.city)
        if len(army.squads) >= RULES["max_squads"]:
            raise RuleError(f"{army.id} 已有 {RULES['max_squads']} 支小隊")
        spec = parse_squad(order.get("squad"))
        self.pay(faction, city, [(spec, spec["soldiers"])])
        army.add(spec)

    def order_reinforce(self, faction, order):
        army, squad = faction.squad(order.get("squad"))
        city = self.supply_city(faction, army.city)
        amount = as_int(order.get("soldiers"), "人數 soldiers")
        if amount < 1:
            raise RuleError("補員人數必須大於 0")
        if squad.soldiers + amount > RULES["squad_max"]:
            raise RuleError(f"{squad.id} 現有 {squad.soldiers} 人，補員後會超過 {RULES['squad_max']}")
        spec = {"unit": squad.unit, "weapon": squad.weapon, "armor": squad.armor, "gear": squad.gear}
        self.pay(faction, city, [(spec, amount)])
        total = squad.soldiers + amount
        squad.morale = (squad.morale * squad.soldiers + squad.max_morale * amount) / total
        squad.soldiers = total

    def order_raise(self, faction, order):
        city = self.supply_city(faction, lookup(self.cities, order.get("city", faction.capital), "城池 city"))
        if len(faction.armies) >= RULES["max_armies"]:
            raise RuleError(f"部隊數已達上限 {RULES['max_armies']}")
        name, formation, specs, notes = parse_army(order)
        if notes:
            raise RuleError(";".join(notes))
        self.pay(faction, city, [(s, s["soldiers"]) for s in specs])
        army = faction.new_army(name, formation, city.id)
        for spec in specs:
            army.add(spec)
        army.food = army.max_food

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
            raise RuleError(f"資金不足：換裝需要 {cost}，現有 {faction.gold}")
        faction.gold -= cost
        squad.weapon, squad.armor, squad.gear = new["weapon"], new["armor"], new["gear"]
        squad.refresh()
        squad.morale = min(squad.morale, squad.max_morale)

    def order_transfer(self, faction, order):
        """小隊改編：to 為同城的我方部隊 id，或 "new" 另立新部隊。"""
        source, squad = faction.squad(order.get("squad"))
        if not source.city:
            raise RuleError("行軍途中無法改編")
        if order.get("to") == "new":
            if len(faction.armies) >= RULES["max_armies"]:
                raise RuleError(f"部隊數已達上限 {RULES['max_armies']}")
            target = faction.new_army(order.get("name"), source.formation, source.city)
            target.food = source.food
        else:
            target = faction.army(order.get("to"))
        if target is source:
            raise RuleError("小隊已在該部隊")
        if target.city != source.city:
            raise RuleError("兩支部隊必須在同一座城")
        if len(target.squads) >= RULES["max_squads"]:
            raise RuleError(f"{target.id} 已有 {RULES['max_squads']} 支小隊")
        source.squads.remove(squad)
        target.squads.append(squad)
        target.food = min(target.food, source.food)

    # ---------------------------------------------------------------- 行軍
    def march(self, army):
        if army.city:
            if not army.destination or army.destination == army.city:
                return
            nxt = self.step[army.city][army.destination]
            army.road = {"from": army.city, "to": nxt, "done": 0, "length": self.cities[army.city].neighbors[nxt]}
            army.city = None
        army.moved = True
        army.road["done"] += army.speed
        if army.road["done"] >= army.road["length"]:
            army.city = army.road["to"]
            army.road = None
            army.retreating = False
            if army.destination == army.city:
                army.destination = None

    def exits(self, army):
        """可供撤退的鄰城：沒有敵軍駐留。"""
        return [c for c in self.cities[army.city].neighbors if not self.armies_in(c, other(army.side))]

    def withdraw(self, army, routed):
        """離開目前城池，往最安全的鄰城撤退；無路可退則全滅。"""
        foe = other(army.side)
        options = self.exits(army)
        if not options:
            for squad in army.squads:
                self.factions[foe].kill_value += squad.value
                squad.soldiers = 0
            self.event("destroyed", f"{SIDE_NAMES[army.side]}「{army.name}」無路可退，全軍覆沒", side=army.side,
                       army=army.id, city=army.city)
            return
        rank = {army.side: 0, None: 1, foe: 2}
        goal = min(options, key=lambda c: (rank[self.cities[c].owner], self.order[army.side].index(c)))
        army.road = {"from": army.city, "to": goal, "done": 0, "length": self.cities[army.city].neighbors[goal]}
        army.city = None
        army.destination = goal
        army.retreating = routed
        army.moved = True

    # ---------------------------------------------------------------- 遭遇
    def encounter(self, city):
        present = {side: self.armies_in(city.id, side) for side in SIDES}
        if not present["west"] or not present["east"]:
            return
        states = {}
        for side in SIDES:
            mine, foes = present[side], present[other(side)]
            states[side] = {
                "day": self.day, "weather": self.weather, "city": self.city_view(side, city),
                "defending": city.owner == side,
                "my_armies": [a.view() for a in mine], "enemy_armies": [a.view() for a in foes],
                "my_power": round(sum(a.power for a in mine), 1),
                "enemy_power": round(sum(a.power for a in foes), 1),
            }
        stance = {side: self.stance(side, self.ask(side, "engage", states[side]), states[side]) for side in SIDES}
        if "attack" not in stance.values():
            self.event("standoff", f"兩軍在{city.name}對峙", city=city.id)
            return
        for side in SIDES:
            if stance[side] == "avoid":
                self.evade(side, present, city)
        if present["west"] and present["east"]:
            self.fight(city, present)

    def stance(self, side, answer, state):
        if isinstance(answer, bool):
            answer = "attack" if answer else "hold"
        if isinstance(answer, str) and answer in STANCES:
            return answer
        if answer is not None:
            self.problem(side, f"engage() 必須回傳 {' / '.join(STANCES)}，收到 {short(answer)}")
        return "attack" if state["my_power"] >= state["enemy_power"] * 0.9 else "hold"

    def evade(self, side, present, city):
        rule = RULES["evade"]
        pace = max(a.speed for a in present[other(side)])
        for army in list(present[side]):
            chance = rule["base"] + rule["speed"] * (army.speed - pace)
            chance += rule["stealth"] if army.stealth else 0
            chance += rule["fog"] if self.weather == "fog" else 0
            if self.exits(army) and self.rng.random() < min(rule["max"], max(rule["min"], chance)):
                present[side].remove(army)
                self.withdraw(army, routed=False)
                self.event("evaded", f"{SIDE_NAMES[side]}「{army.name}」在{city.name}成功避戰", side=side,
                           army=army.id, city=city.id)
            else:
                self.event("caught", f"{SIDE_NAMES[side]}「{army.name}」在{city.name}避戰失敗", side=side,
                           army=army.id, city=city.id)

    def fight(self, city, present):
        roster = {side: [{"id": s.id, "army": a.id, "unit": s.unit, "weapon": s.weapon, "armor": s.armor,
                          "gear": s.gear} for a in present[side] for s in a.squads] for side in SIDES}
        formations = {a.id: a.formation for side in SIDES for a in present[side]}
        battle = Battle(city, present, self.weather, self.rng,
                        ask=lambda side, state: self.ask(side, "battle", dict(state, day=self.day)),
                        note=self.problem)
        report = battle.run()
        winner = report["winner"]
        for side in SIDES:
            self.factions[other(side)].kill_value += report["lost_value"][side]
            self.fought.update(a.id for a in present[side])
        count = report["summary"]
        losses = (f"西軍 {count['west']['before']}→{count['west']['after']} 人，"
                  f"東軍 {count['east']['before']}→{count['east']['after']} 人")
        if winner:
            text = f"{city.name}之戰：{SIDE_NAMES[winner]}獲勝（{losses}）"
        else:
            text = f"{city.name}之戰：{'兩軍俱潰' if report['outcome'] == 'collapse' else '未分勝負'}（{losses}）"
        self.event("battle", text, city=city.id, winner=winner, outcome=report["outcome"])
        self.day_battles.append({"city": city.id, "winner": winner, "outcome": report["outcome"], "text": text,
                                 "roster": roster, "formations": formations, "rounds": battle.log})
        if report["outcome"] == "undecided":
            losers = []
        elif winner:
            losers = [other(winner)]
        else:       # 兩軍俱潰：城主留守，其餘撤退
            losers = [side for side in SIDES if side != city.owner]
        self.sweep()
        for side in losers:
            for army in list(present[side]):
                if army.squads:
                    self.withdraw(army, routed=True)
        self.sweep()

    def sweep(self):
        """移除人數過少的小隊與空部隊。"""
        for faction in self.factions.values():
            for army in faction.armies:
                army.squads = [s for s in army.squads if s.soldiers >= 5]
            faction.armies = [a for a in faction.armies if a.squads]

    # ---------------------------------------------------------------- 攻城
    def besiege(self, city):
        for side in SIDES:
            armies = [a for a in self.armies_in(city.id, side) if a.id not in self.fought]
            if not armies or city.owner == side or self.armies_in(city.id, other(side)):
                continue
            city.defense -= sum(a.siege for a in armies)
            if city.defense <= 0:
                previous = city.owner
                city.owner = side
                city.defense = city.max_defense * RULES["captured_defense"]
                city.recruit_left = 0
                self.event("captured", f"{SIDE_NAMES[side]}攻下{city.name}", city=city.id, side=side)
            elif city.owner:
                self.event("siege", f"{SIDE_NAMES[side]}圍攻{city.name}，城防剩 {city.defense:.0f}",
                           city=city.id, side=side)

    # ---------------------------------------------------------------- 日終
    def end_of_day(self):
        for side in SIDES:
            faction = self.factions[side]
            faction.gold += self.income(side)
            for army in faction.armies:
                home = army.city and self.cities[army.city].owner == side
                if home:
                    army.food = army.max_food
                    gain = TRAITS[self.cities[army.city].trait].get("rest", RULES["rest_home"])
                else:
                    army.food = max(0, min(army.food, army.max_food) - 1)
                    gain = RULES["rest_field"]
                if army.food == 0:
                    self.event("starving", f"{SIDE_NAMES[side]}「{army.name}」斷糧", side=side, army=army.id,
                               private=side)
                for squad in army.squads:
                    if army.food == 0:
                        squad.soldiers -= max(1, int(squad.soldiers * RULES["starve_loss"]))
                        squad.morale = max(1.0, squad.morale - RULES["starve_morale"])
                    else:
                        squad.morale = min(squad.max_morale, squad.morale + gain)
        self.sweep()
        for city in self.cities.values():
            city.recruit_left = city.recruit
            besieged = any(self.armies_in(city.id, side) for side in SIDES if side != city.owner)
            if not besieged:
                city.defense = min(city.max_defense, city.defense + RULES["repair"])

    def score(self, side):
        faction = self.factions[side]
        cities = sum(1 for c in self.cities.values() if c.owner == side)
        army = sum(a.value for a in faction.armies)
        return round(cities * RULES["score_city"] + army * RULES["score_army"]
                     + faction.kill_value * RULES["score_kill"])

    def judge(self):
        fallen = [side for side in SIDES if self.cities[self.factions[side].capital].owner != side]
        if len(fallen) == 1:
            winner = other(fallen[0])
            city = self.cities[self.factions[fallen[0]].capital]
            reason = f"{SIDE_NAMES[winner]}攻陷敵方本城{city.name}"
        elif fallen or self.day >= RULES["max_days"]:
            west, east = self.score("west"), self.score("east")
            winner = "west" if west > east else "east" if east > west else None
            reason = "雙方本城同日失守" if fallen else f"{RULES['max_days']} 日期滿"
            reason += f"，{SIDE_NAMES[winner]}以分數獲勝" if winner else "，分數相同平手"
        else:
            return
        self.result = {"winner": winner, "reason": reason, "days": self.day}
        self.event("end", reason, winner=winner)

    # ---------------------------------------------------------------- 回放
    def record(self):
        armies = []
        for side in SIDES:
            for a in self.factions[side].armies:
                armies.append({
                    "id": a.id, "side": side, "name": a.name, "city": a.city, "road": dict(a.road) if a.road else None,
                    "soldiers": a.soldiers, "power": round(a.power), "formation": a.formation, "food": a.food,
                    "retreating": a.retreating,
                    "squads": [[s.id, s.unit, s.weapon, s.armor, s.gear, s.soldiers, round(s.morale), s.row]
                               for s in a.squads],
                })
        self.frames.append({
            "day": self.day, "weather": self.weather,
            "owners": {cid: c.owner for cid, c in self.cities.items()},
            "defense": {cid: round(c.defense) for cid, c in self.cities.items()},
            "gold": {side: self.factions[side].gold for side in SIDES},
            "score": {side: self.score(side) for side in SIDES},
            "armies": armies,
            "events": [{"type": e["type"], "text": e["text"], "city": e.get("city")} for e in self.day_events],
            "battles": self.day_battles,
        })

    def replay(self):
        return {
            "map": {"id": self.map_id, "name": self.map["name"], "width": self.map["width"],
                    "height": self.map["height"], "capitals": self.map["capitals"],
                    "cities": self.map["cities"], "roads": self.map["roads"]},
            "players": {side: {"name": f.name, "author": f.author} for side, f in self.factions.items()},
            "seed": self.seed, "result": dict(self.result, score={s: self.score(s) for s in SIDES}),
            "frames": self.frames,
        }
