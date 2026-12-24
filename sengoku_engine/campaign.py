"""軍事行動：行軍與航海、路上與城內的遭遇、會戰的善後、攻城。"""
from __future__ import annotations

from dataclasses import replace

from .battle import Battle, Lazy, Site, afloat
from .catalog import RULES, WEATHER
from .model import LIVE, check_unlocked, short
from .realm import BUILDINGS, ENCIRCLE_DECAY, RAID, REALM, ROUTES, SHIPS, SIEGES
from .sight import relation

STANCES = ("attack", "hold", "avoid")


class Campaign:
    """Match 的一部分：每天「下令」之後、「日終結算」之前發生的事。"""

    # ---------------------------------------------------------------- 行軍
    def sky(self, road):
        """道路上的天候：取較近一端所在地方的天候。"""
        near = road["from"] if road["done"] * 2 < road["length"] else road["to"]
        return self.climate.weather[self.cities[near].region]

    def daily_pace(self, army):
        """這支部隊今天在目前道路上能走多少路程。"""
        kind = army.road["kind"]
        bonus = self.factions[army.side].bonus
        if kind == "sea":
            return army.sail_speed(bonus.get("sail", 0))
        rule = ROUTES[kind]
        slow = rule["march"] * (1 + (WEATHER[self.sky(army.road)]["march"] - 1) * rule["weather"])
        return army.speed * (1 + (bonus.get("highway", 0) if kind == "highway" else 0)) / slow

    def march(self, army):
        """走完一天的路程；經過的路段記在 self.trails，用來判斷路上的遭遇。"""
        time = 1.0              # 今天剩下的時間
        while time > 1e-9:
            if army.city:
                if not army.destination or army.destination == army.city or army.pace == "ambush":
                    return
                here, nxt = self.cities[army.city], self.paths[army.route][1][army.city][army.destination]
                road = {"from": here.id, "to": nxt, "done": 0.0, "length": here.neighbors[nxt], "kind": here.roads[nxt]}
                if road["kind"] == "sea" and not self.embark(army):
                    army.destination = None
                    return
                army.road, army.city = road, None
            pace, road = self.daily_pace(army), army.road
            before, left = road["done"], road["length"] - road["done"]
            steps = min(left, pace * time)
            road["done"] += steps
            army.moved = army.moved or steps > 0
            self.trails.setdefault(frozenset((road["from"], road["to"])), []).append((army, dict(road), before))
            if steps < left - 1e-9 or pace <= 0:
                return
            time -= left / pace
            self.arrive(army)
            if self.stops_at(army):
                return

    def arrive(self, army):
        """抵達道路盡頭的城池。"""
        if army.at_sea:
            self.disembark(army)
        army.city, army.road = army.road["to"], None
        if army.destination == army.city:
            army.destination = None

    def stops_at(self, army):
        """只有在沒有他國部隊的我方或盟國城池可以不停留、直接通過；敗退的部隊一律停下。"""
        retreated, army.retreating = army.retreating, False
        return retreated or not self.shelter(army) or self.strangers(army.city, army.side)

    # ---------------------------------------------------------------- 船隊
    def embark(self, army):
        """登船：先配給國家的船，不夠的人搭雇船並付費。付不出錢就留在港內。"""
        faction, left, taken = self.factions[army.side], army.soldiers, {}
        for kind in sorted(faction.ships, key=lambda k: -SHIPS[k]["attack"]):
            crew = SHIPS[kind]["crew"]
            count = min(faction.ships[kind], -(-left // crew))
            if count > 0 and left > 0:
                taken[kind] = count
                left -= count * crew
        hired = max(0, left)
        fee = round(hired * REALM["hire"])
        if fee > faction.gold:
            self.problem(faction.id, "資金不足以雇船渡海，部隊留在港內", f"{army.id} 需 {fee} 金")
            return False
        self.pay(faction, fee)
        for kind, count in taken.items():
            faction.ships[kind] -= count
        army.ships, army.hired = taken, hired
        return True

    def disembark(self, army):
        faction = self.factions[army.side]
        for kind, count in army.ships.items():
            faction.ships[kind] = faction.ships.get(kind, 0) + count
        army.ships, army.hired = {}, 0

    def lose_ships(self, army, rate):
        """依比例損失船艦（餘數用機率決定）；失去座船的人改搭雇船等級的小船。"""
        for kind, count in list(army.ships.items()):
            gone = count * rate
            gone = min(count, int(gone) + (self.rng.random() < gone % 1))
            army.ships[kind] = count - gone
        army.ships = {k: n for k, n in army.ships.items() if n}
        army.hired = max(0, army.soldiers - sum(SHIPS[k]["crew"] * n for k, n in army.ships.items()))

    def rough_seas(self, army):
        """強風、暴風雨與大雪時，海上的部隊會損失人員與船；船越好損失越少。"""
        weather = self.sky(army.road)
        risk = WEATHER[weather]["sea"]
        if not risk or not army.soldiers:
            return
        rate = risk * self.rng.uniform(0.3, 1.7) / afloat(army)[1]
        lost = sum(s.lose(rate) for s in army.squads)
        self.lose_ships(army, rate)
        faction = self.factions[army.side]
        faction.stats["drowned"] += lost
        self.event("shipwreck", f"{faction.name}「{army.name}」在海上遇{WEATHER[weather]['name']}，損失 {lost} 人", [army.side],
                   faction=army.side, army=army.id, road=[army.road["from"], army.road["to"]], lost=lost)

    # ---------------------------------------------------------------- 撤退
    def withdraw(self, army, routed):
        """離開目前位置：在城內往最安全的鄰城撤退，在路上往回走；無路可退則全滅。"""
        army.pace, army.moved, army.retreating = "normal", True, routed
        if army.road:
            army.road = self.reverse(army.road)
            army.destination = army.road["to"]
            return
        here, fid = self.cities[army.city], army.side
        self.garrison[here.id][fid].remove(army)
        if not self.garrison[here.id][fid]:
            del self.garrison[here.id][fid]
        options = [c for c in here.neighbors if not self.strangers(c, fid)]
        by_land = [c for c in options if here.roads[c] != "sea"]
        if not by_land and options:
            options = options if self.embark(army) else []
        else:
            options = by_land
        if not options:
            self.factions[fid].stats["lost"] += army.soldiers
            self.event("destroyed", f"{self.name(fid)}「{army.name}」在{here.name}無路可退，"
                       f"{army.soldiers} 人全軍覆沒", [fid], faction=fid, army=army.id, city=here.id)
            army.squads = []
            return
        rank = {fid: 0, None: 1}
        goal = min(options, key=lambda c: (rank.get(self.cities[c].owner, 0 if self.allied(fid, self.cities[c].owner) else 2),
                                           here.neighbors[c], c))
        army.road = {"from": here.id, "to": goal, "done": 0.0, "length": here.neighbors[goal], "kind": here.roads[goal]}
        army.city, army.destination = None, goal

    # ---------------------------------------------------------------- 路上的遭遇
    def meetings(self):
        """今天在同一條路上交會的敵對部隊就地遭遇；多支部隊可能同時捲入。"""
        edges = sorted((e for e, rows in self.trails.items() if len({a.side for a, _, _ in rows}) > 1), key=sorted)
        self.rng.shuffle(edges)
        for edge in edges:
            origin = min(edge)          # 統一用離這一端的路程表示位置
            rows = []
            for army, road, before in self.trails[edge]:
                if army.squads and self.fought.get(army.id, 0) <= RULES["brush_off"]:
                    start, end = before, road["done"]
                    if road["from"] != origin:
                        start, end = road["length"] - start, road["length"] - end
                    rows.append((army, road, start, end))
            involved, spot = {}, None
            for i, (a, _, a0, a1) in enumerate(rows):
                for b, _, b0, b1 in rows[i + 1:]:
                    gap, after = a0 - b0, a1 - b1
                    if a.side == b.side or self.friendly(a.side, b.side) or abs(gap) < 1e-9 or gap * after > 1e-9:
                        continue
                    if abs(after) < 1e-9 and (a.city or b.city):    # 前後抵達同一座城：在城內才會碰面
                        continue
                    if self.unseen(a) and self.unseen(b):
                        continue
                    spot = a0 + (a1 - a0) * gap / (gap - after) if spot is None else spot
                    involved[a.id] = involved[b.id] = True
            if spot is None:
                continue
            present, places = {}, {}
            for army, road, _, _ in rows:
                if army.id in involved and army.id not in places:
                    present.setdefault(army.side, []).append(army)
                    places[army.id] = road
            self.meet_on_road(origin, spot, present, places)

    def unseen(self, army):
        """路上不會被對方發現的部隊。海上無處可躲。"""
        return not army.at_sea and self.hidden(army)

    def meet_on_road(self, origin, spot, present, places):
        road = next(iter(places.values()))
        length, kind = road["length"], road["kind"]
        ends = [origin, road["to"] if road["from"] == origin else road["from"]]
        near = self.cities[ends[0] if spot * 2 < length else ends[1]]
        landmark = self.landmarks.get(frozenset(ends))
        name = landmark or f"{'—'.join(self.cities[c].name for c in ends)}{ROUTES[kind]['name']}"
        site = Site(name, ROUTES[kind]["terrain"], self.climate.weather[near.region], self.climate.temperature[near.region],
                    road={"ends": ends, "at": round(spot, 2), "length": length, "kind": kind})

        def halt(army):
            """在交會處停下來打仗：把部隊放回路上，離交會點略退一點，隔天前進時會再次遭遇。"""
            old = places[army.id]
            if army.at_sea and kind != "sea":
                self.disembark(army)
            if kind == "sea" and not army.at_sea:   # 今天已上岸，回到船上迎戰
                self.embark(army) or setattr(army, "hired", army.soldiers)
            done = spot if old["from"] == origin else length - spot
            army.road = dict(old, done=max(0.0, min(length, done) - 0.01))
            army.city = None

        planned = {army.id: army.city for group in present.values() for army in group}
        everyone = [army for group in present.values() for army in group]
        self.encounter(site, present, halt)
        for army in everyone:       # 打贏的部隊用今天剩下的時間繼續趕路；只是趕走小股敵軍就幾乎沒有耽擱
            spent = self.fought.get(army.id)
            if spent is None or not army.squads or army.retreating:
                continue
            goal, old = planned[army.id], places[army.id]
            if spent > RULES["brush_off"]:
                army.road["done"] += (old["done"] - army.road["done"]) * (1 - spent) * 0.98
            elif goal:
                if army.at_sea:
                    self.disembark(army)
                army.city, army.road = goal, None
            else:
                army.road["done"] = old["done"]

    # ---------------------------------------------------------------- 遭遇
    def city_site(self, city):
        wall = city.wall * city.defense / city.max_defense if city.max_defense else 0.0
        return Site(city.name, city.terrain, self.climate.weather[city.region], self.climate.temperature[city.region],
                    defender=city.owner, wall=wall, city=city)

    def encounter(self, site, present, halt=None):
        """同一地點的各國表態，敵對的國家打成一場或數場會戰。halt：路上遭遇時，讓部隊停在交戰地點。"""
        sides = [fid for fid in self.factions if present.get(fid)]
        if len(sides) < 2:
            return
        lurking = {fid for fid in sides if self.lurks(present[fid], site)}
        rivals = {fid: [o for o in sides if o != fid and not self.friendly(fid, o)] for fid in sides}
        known = {fid: [o for o in rivals[fid] if o not in lurking] for fid in sides}
        power = {fid: round(sum(a.power for a in present[fid]), 1) for fid in sides}
        views = {fid: [a.view() for a in present[fid]] for fid in sides}
        city = site.city

        def state_for(fid):
            return {
                **self.calendar(), "place": site.name, "terrain": site.terrain, "local_weather": site.weather,
                "city_id": city.id if city else None, "road": site.road, "defending": bool(city) and city.owner == fid, "wall": round(site.wall, 3),
                "city": self.city_view(city, fid) if city else None,
                "my_armies": views[fid], "enemy_armies": [dict(view, faction=o) for o in known[fid] for view in views[o]],
                "trapped": bool(city) and city.id in self.ringed and city.owner == fid,
                "my_power": power[fid], "enemy_power": round(sum([power[o] for o in known[fid]]), 1),
                "powers": {o: power[o] for o in known[fid]},
            }
        asked = [fid for fid in sides if known[fid]]
        answers = self.ask("engage", Lazy(asked, state_for))
        stance = {fid: self.stances(fid, answers.get(fid), power, known[fid], bool(city) and city.owner == fid) if fid in asked else {} for fid in sides}
        where = {"city": city.id} if city else {"road": site.road["ends"]}
        if all(s != "attack" for row in stance.values() for s in row.values()):
            if city and any(rivals.values()):
                self.event("standoff", f"{'、'.join(map(self.name, sides))}在{site.name}對峙", sides, **where)
            return

        def hostile(a, b):
            return stance[a].get(b) == "attack" or stance[b].get(a) == "attack"

        for fid in sides:
            chasers = [o for o in rivals[fid] if present.get(o) and stance[o].get(fid) == "attack"]
            if chasers and "attack" not in stance[fid].values() and all(stance[fid].get(o) == "avoid" for o in chasers):
                self.evade(fid, chasers, present, site, where)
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
                enemies = {a: {b for b in group if b != a and hostile(a, b)} for a in group}
                tricked = {a for a in group if a not in lurking and any(b in lurking for b in enemies[a])}
                sortie = site.wall and "attack" in stance.get(site.defender, {}).values()       # 出城迎戰：得不到城牆的保護
                self.fight(replace(site, wall=0.0) if sortie else site, {fid: present[fid] for fid in group}, enemies, tricked, halt)

    def lurks(self, armies, site):
        """埋伏成功：全部部隊都沒被對方發現。城內要靠地形掩蔽，路上則隱密部隊也算。"""
        if site.city:
            return all(a.pace == "ambush" and not a.moved and self.hidden(a) for a in armies)
        return all(self.unseen(a) for a in armies)

    def city_view(self, city, fid):
        """engage() 收到的城池資料，欄位與 command() 的 cities 相同。"""
        return {**city.fixed(), **dict(zip(LIVE, city.live())), "owner": relation(fid, city.owner), "visible": True}

    def stances(self, fid, answer, power, rivals, home):
        """解讀 engage() 的回傳：一個字串套用到所有對手，或用 dict 分別指定。home：在自己的城內，沒把握就不出城。"""
        def default(other):
            return "attack" if power[fid] >= power[other] * (1.3 if home else 0.9) else "hold"

        def read(value, other):
            if isinstance(value, bool):
                value = "attack" if value else "hold"
            if isinstance(value, str) and value in STANCES:
                return value
            if value is not None:
                self.problem(fid, f"engage() 必須回傳 {' / '.join(STANCES)}，收到 {short(value)}")
            return default(other)

        table = answer if isinstance(answer, dict) else {"all": answer}
        return {o: read(table.get(o, table.get("all")), o) for o in rivals}

    def evade(self, fid, chasers, present, site, where):
        rule = RULES["evade"]
        pace = max(a.speed for o in chasers for a in present[o])
        for army in list(present[fid]):
            chance = rule["base"] + rule["speed"] * (army.speed - pace)
            chance += rule["stealth"] if army.stealth else 0
            chance += rule["fog"] if site.weather == "fog" else 0
            chance *= 0.5 if site.city and site.city.id in self.ringed else 1.0     # 被圍得水洩不通
            free = site.city is None or any(not self.strangers(c, fid) for c in site.city.neighbors)
            involved = [fid, *chasers]
            if free and self.rng.random() < min(rule["max"], max(rule["min"], chance)):
                lost = self.stragglers(army, pace)
                self.event("evaded", f"{self.name(fid)}「{army.name}」在{site.name}成功避戰，脫隊 {lost} 人", involved,
                           faction=fid, army=army.id, lost=lost, **where)
                if not army.squads:
                    present[fid].remove(army)
                    continue
                if site.city:
                    self.withdraw(army, routed=False)
                else:                               # 路上：從旁溜過，照原計畫前進
                    present[fid].remove(army)
            else:
                self.event("caught", f"{self.name(fid)}「{army.name}」在{site.name}避戰失敗", involved,
                           faction=fid, army=army.id, **where)

    def stragglers(self, army, pace):
        """避戰脫離時脫隊的人數：敵軍越快，被咬住的人越多；士氣也會下降。"""
        rule, lost = RULES["evade"], 0
        for squad in army.squads:
            lost += squad.lose(min(0.4, rule["loss"] * (pace / squad.speed) ** 2 * squad.fx.get("pursuit_taken", 1.0)))
            squad.morale = max(1.0, squad.morale - rule["morale"])
        army.squads = [s for s in army.squads if s.soldiers >= 5]
        self.factions[army.side].stats["lost"] += lost
        return lost

    def day_spent(self, power, foes, rounds):
        """會戰占去一天的多少：對手越弱，越只需要分兵應付。"""
        return min(1.0, rounds / RULES["battle_rounds"] * min(1.0, 2 * foes / max(1, power)))

    def fight(self, site, armies, hostile, surprised, halt):
        armies = {fid: list(group) for fid, group in armies.items()}
        if halt:
            for group in armies.values():
                for army in group:
                    halt(army)
            self.locate()
        everyone = [a for group in armies.values() for a in group]
        squads = [[a.id, a.name, a.formation, a.leader and [a.leader.kind, a.leader.name, a.leader.level], a.pace,
                   dict(a.ships), a.hired] for a in everyone]
        today = self.day

        def permits(fid, formation):
            check_unlocked(self.factions[fid], None, formation=formation)
        battle = Battle(site, armies, hostile, self.rng,
                        ask=lambda states: self.ask("battle", Lazy(states, lambda f: dict(states[f], day=today))),
                        note=self.problem, bonuses={fid: self.factions[fid].bonus for fid in armies},
                        surprised=surprised, permits=permits,
                        trap={site.defender: RULES["trapped"]} if site.city and site.city.id in self.ringed else None)
        report = battle.run()
        sides, sea = report["sides"], site.terrain == "sea"
        kind = "sea" if sea else "city" if site.city else "field"
        for fid, side in sides.items():
            stats = self.factions[fid].stats
            stats["lost"] += side["before"] - side["after"]
            stats["killed"] += side["kills"]
            stats[{"win": "wins", "lose": "losses"}.get(side["result"], "draws")] += 1
            stats["sea_battles"] += sea
            stats["ambushes"] += bool(surprised) and fid not in surprised
            spent = self.day_spent(side["power"], sum(sides[o]["power"] for o in hostile[fid]), report["rounds"])
            for army in armies[fid]:
                self.fought[army.id] = max(spent, self.fought.get(army.id, 0))
        winners = [f for f, s in sides.items() if s["result"] == "win"]
        losers = [f for f, s in sides.items() if s["result"] == "lose"]
        count = "，".join(f"{self.name(f)} {s['before']}→{s['after']}" for f, s in sides.items())
        if winners:
            head = f"{'、'.join(map(self.name, winners))}擊敗{'、'.join(map(self.name, losers)) or '敵軍'}"
        else:
            head = "同歸於盡" if any(s["result"] == "collapse" for s in sides.values()) else "未分勝負"
        text = f"{site.name}{'海戰' if sea else '之戰'}：{'奇襲！' if surprised else ''}{head}（{count}）"
        where = {"city": site.city.id} if site.city else {"road": site.road["ends"]}
        self.event("battle", text, sides, winners=winners, kind=kind, place=site.name, surprised=sorted(surprised),
                   sides={f: {"before": s["before"], "after": s["after"], "result": s["result"]} for f, s in sides.items()}, **where)
        self.day_battles.append(dict(
            report, city=site.city.id if site.city else None, road=site.road, place=site.name, kind=kind, day=self.day,
            terrain=site.terrain, weather=site.weather, temperature=site.temperature, owner=site.defender,
            wall=round(site.wall, 3), defense=round(site.city.defense) if site.city else 0, text=text,
            surprised=sorted(surprised), armies=squads, formations={a.id: a.formation for a in everyone}))
        self.aftermath(site, armies, sides, sea)
        self.locate()

    def aftermath(self, site, armies, sides, sea):
        """會戰後：船艦損失與拿捕、練度與大將經驗、大將陣亡、敗者撤離。"""
        rule, baggage = RULES["training"], RULES["baggage"]
        prizes, routed = {}, any(side["result"] == "lose" for side in sides.values())
        for fid, side in sides.items():
            won, faction = side["result"] == "win", self.factions[fid]
            for army in armies[fid]:
                army.record["battles"] += 1
                army.record["wins"] += won
                if won and routed:                  # 敗軍丟下的兵糧
                    army.food = min(army.max_food, army.food + baggage["seized"])
                elif side["result"] == "lose":
                    army.food = int(army.food * (1 - baggage["lost"]))
                if sea and army.ships:
                    before = dict(army.ships)
                    self.lose_ships(army, 0.8 * (1 - side["after"] / max(1, side["before"])))
                    if not won:
                        for kind, count in before.items():
                            prizes[kind] = prizes.get(kind, 0) + count - army.ships.get(kind, 0)
                for squad in army.squads:
                    gain = rule["battle"] + rule["victory"] * won
                    squad.training = min(100.0, squad.training + gain * (1 - squad.training / 120))
                army.squads = [s for s in army.squads if s.soldiers >= 5]
                leader = army.leader
                if leader:
                    if side["result"] == "lose" and self.rng.random() < REALM["leader_death"]:
                        army.leader = None
                        self.event("leader", f"{self.name(fid)}{leader.data['name']}{leader.name}於{site.name}討死", [*sides],
                                   faction=fid, army=army.id, **({"city": site.city.id} if site.city else {"road": site.road["ends"]}))
                    else:
                        foes = max(1, sum(s["power"] for f, s in sides.items() if f != fid))
                        leader.learn((14 if won else 6) * min(2.0, max(0.4, foes / max(1, side["power"]))))
            # 敗者撤離；同歸於盡時由城主留守，其餘撤離
            if side["result"] == "lose" or (side["result"] == "collapse" and site.defender != fid):
                for army in armies[fid]:
                    if army.squads:
                        self.withdraw(army, routed=True)
            self.sweep(faction)
        winners = [fid for fid, side in sides.items() if side["result"] == "win" and self.factions[fid].armies]
        if prizes and winners:                      # 勝方拿捕三分之一失去的船
            ships = self.factions[winners[0]].ships
            for kind, count in prizes.items():
                ships[kind] = ships.get(kind, 0) + count // 3

    @staticmethod
    def sweep(faction):
        """移除人數過少的小隊與空部隊。"""
        for army in faction.armies:
            army.squads = [s for s in army.squads if s.soldiers >= 5]
        faction.armies = [a for a in faction.armies if a.squads]

    # ---------------------------------------------------------------- 攻城
    def guards(self, city):
        """守城的部隊：城主與其盟國在城內的部隊。"""
        if not city.owner:
            return []
        return [a for fid, armies in self.garrison.get(city.id, {}).items()
                if fid == city.owner or self.allied(fid, city.owner) for a in armies]

    @staticmethod
    def holding(city, guard_power, power):
        """守軍讓攻城方出不了力的程度（0~1）：守軍戰力達到攻方的一定比例就完全攻不動，城牆越堅固需要的守軍越少。"""
        if not guard_power:
            return 0.0
        wall = city.wall * max(0.0, city.defense) / city.max_defense if city.max_defense else 0.0
        return min(1.0, guard_power / max(1, power) / (RULES["garrison"]["ratio"] * (1 - wall)))

    def besiege(self, city):
        """他國部隊依各自的攻城方式行動。守軍越多，攻城進度越慢；今天打過會戰的部隊只剩一部分時間能攻城。

        多國同時攻城由當日出力最多者佔領。"""
        present = {fid: list(armies) for fid, armies in self.garrison.get(city.id, {}).items()
                   if fid != city.owner and not (city.owner and self.friendly(fid, city.owner))}
        time = {a.id: 1 - self.fought.get(a.id, 0) for armies in present.values() for a in armies}
        present = {fid: armies for fid, armies in present.items() if any(time[a.id] > 0 for a in armies)}
        if not present:
            return
        guards = self.guards(city)
        guard_power = sum(a.power for a in guards)
        ringing = [a for armies in present.values() for a in armies if a.siege_mode == "encircle"]
        cut_off = bool(ringing) and sum(a.power for a in ringing) > guard_power
        if cut_off:
            self.encircled.add(city.id)
            city.stores = max(0.0, city.stores - 1)
        held = self.holding(city, guard_power, sum(a.power * time[a.id] for armies in present.values() for a in armies))
        effort = {}
        for fid, armies in present.items():
            bonus = self.factions[fid].bonus
            for army in armies:
                mode, share = army.siege_mode, time[army.id] * (1 - held)
                if mode == "raid":
                    if share > 0.05:
                        self.raid(army, city, share)
                    continue
                power = army.siege(city.kind["cannon"]) * (1 + bonus.get("siege", 0)) * SIEGES[mode]["power"] * share
                if power > 0:
                    effort[fid] = effort.get(fid, 0) + power * (1 - city.fx.get("resist", 0))
                self.under_fire(army, city, bonus, held, time[army.id])
        if cut_off and city.stores <= 0:
            city.defense -= city.max_defense * ENCIRCLE_DECAY * (1 - held)
        for fid in present:
            self.sweep(self.factions[fid])
        blocked = f"，守軍{'死守' if held >= 1 else '抵抗'}" if held > 0.05 else ""
        involved = [*present, *([city.owner] if city.owner else [])]
        leader = max(effort or present, key=lambda f: effort.get(f, 0) or sum(a.power for a in present[f]))
        if not effort:
            if cut_off or held:
                self.event("siege", f"{'、'.join(map(self.name, present))}{'包圍' if cut_off else '攻打'}{city.name}{blocked}"
                           + (f"，城內存糧剩 {city.stores:.0f} 天" if cut_off else ""), involved, city=city.id, faction=leader)
            return
        city.defense -= sum(effort.values())
        if city.defense > 0:
            how = f"，存糧剩 {city.stores:.0f} 天" if cut_off else ""
            self.event("siege", f"{'、'.join(map(self.name, effort))}圍攻{city.name}{blocked}，城防剩 {city.defense:.0f}{how}", involved,
                       city=city.id, faction=leader)
            return
        for army in guards:                         # 城破時還在城內的守軍只能突圍
            self.break_out(army, city)
        best = max(effort.values())
        self.capture(city, self.rng.choice([f for f, power in effort.items() if power == best]), involved)

    def break_out(self, army, city):
        """落城：守軍損失一部分後突圍，往鄰城敗走。"""
        lost = 0
        for squad in army.squads:
            lost += squad.lose(RULES["garrison"]["fallen"])
            squad.morale = max(1.0, squad.morale * 0.4)
        faction = self.factions[army.side]
        faction.stats["lost"] += lost
        self.event("breakout", f"{city.name}城破，{faction.name}「{army.name}」突圍，損失 {lost} 人", [army.side, city.owner],
                   faction=army.side, army=army.id, city=city.id, lost=lost)
        self.withdraw(army, routed=True)
        self.sweep(faction)

    def under_fire(self, army, city, bonus, held, time):
        """攻城方的損失：櫓與守軍的射擊，以及強攻。"""
        rate = city.fx.get("shoot", 0)
        if army.siege_mode != "encircle":
            rate += RULES["garrison"]["shoot"] * held
        if army.siege_mode == "storm":
            loss = city.kind["storm"] * (1 + city.fx.get("storm", 0) + held)
            loss *= max(0.2, 1 + bonus.get("storm", 0) + (army.leader.trait("storm") if army.leader else 0))
            rate += loss * max(0.3, city.defense / max(1, city.max_defense))
        if rate > 0 and time > 0:
            lost = sum(s.lose(rate * time) for s in army.squads)
            self.factions[army.side].stats["stormed"] += lost

    def raid(self, army, city, part=1.0):
        """掠奪：奪取金錢與米、補充兵糧，並降低民忠。"""
        share = part * min(1.0, army.soldiers / RAID["scale"]) * (0.4 + city.loyalty / 170)
        gold, rice = round(city.base_income * RAID["gold"] * share), round(city.base_farm * RAID["rice"] * share)
        victim, faction = self.factions.get(city.owner), self.factions[army.side]
        if victim:
            gold = min(gold, victim.gold)
            victim.gold -= gold
            victim.rice = max(0.0, victim.rice - rice)
        faction.gold += gold
        faction.rice += rice
        faction.stats["looted"] += gold
        army.food = min(army.max_food, army.food + RAID["food"])
        city.loyalty = max(0.0, city.loyalty - RAID["loyalty"] * share)
        self.event("raid", f"{faction.name}「{army.name}」掠奪{city.name}，得 {gold} 金、{rice} 米",
                   [faction.id, *([city.owner] if city.owner else [])], city=city.id, faction=faction.id, gold=gold, rice=rice)

    def capture(self, city, victor, involved):
        """佔領城池：分到前城主的金庫與米倉，城內毀掉一座建築，民忠重新計算。"""
        previous, faction = city.owner, self.factions[victor]
        gold = rice = 0
        if previous:                    # 國庫平均分散在各城：失去一座城就失去一份
            loser, count = self.factions[previous], len(self.owned(previous))
            gold, rice = loser.gold // count, int(loser.rice / count)
            loser.gold, loser.rice = loser.gold - gold, loser.rice - rice
            faction.gold, faction.rice = faction.gold + gold, faction.rice + rice
            loser.stats["fallen"] += 1
            loser.fallen_by = victor
        burnt = None
        if city.buildings and previous:
            burnt = self.rng.choice(city.buildings)
            city.buildings.remove(burnt)
        self.hand_over(city, victor, REALM["loyalty"]["captured"] if previous else REALM["loyalty"]["neutral"])
        faction.stats["taken"] += 1
        self.event("captured", f"{self.name(victor)}攻下{city.name}" + (f"（原屬{self.name(previous)}）" if previous else "")
                   + (f"，{BUILDINGS[burnt]['name']}焚毀" if burnt else ""),
                   involved, city=city.id, faction=victor, **({"from": previous, "loot": gold, "loot_rice": rice} if previous else {}))

    def hand_over(self, city, owner, loyalty):
        """城池易主（或獨立）：興建中的建築作廢，城防只剩一部分。"""
        faction = self.factions.get(owner)
        bonus = faction.bonus if faction else {}
        city.owner, city.project, city.recruit_left = owner, None, 0
        city.loyalty = float(loyalty)
        city.rebuild(bonus)
        city.defense = city.max_defense * REALM["captured_defense"]
        city.economy(bonus, self.tax_rate(faction))


