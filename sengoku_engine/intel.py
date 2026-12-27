"""情報戰：使番傳遞的時間與截獲、細作、虛報的敵軍，以及居城的遷移。"""
from __future__ import annotations

import json

from .model import RuleError, lookup
from .realm import GUISES, MISSIONS, REALM
from .sight import relation

# 要靠使番送到部隊手上的軍令；對城池與國政的指令當天就生效
DISPATCHED = ("move", "pace", "siege", "formation", "row", "guise", "transfer", "merge", "recruit", "reinforce", "equip", "appoint")
TO_SQUAD = ("row", "transfer", "reinforce", "equip")       # 其中以小隊編號指定對象的
SPY_ACTS = {**MISSIONS, "recall": {"name": "召回"}}
TALES = {"large": 1, "small": 0}            # 要讓反間誇大還是縮小：REALM["intel"]["spy"]["lie"] 的第幾項


class Intel:
    """Match 的一部分：消息怎麼傳、怎麼被偷看、怎麼造假。"""

    # ---------------------------------------------------------------- 使番
    def silent(self, faction):
        """音訊斷絕的城：被切斷補給、裡面又沒有我方忍者可以潛出送信。"""
        found = [c for c in self.ringed if self.cities[c].owner and (self.cities[c].owner == faction.id or (
            self.friendly(faction.id, self.cities[c].owner) and self.armies_in(c, faction.id)))]
        return frozenset(c for c in found if not any(a.stealth for a in self.armies_in(c, faction.id)))

    def ride(self, faction, city, home=None):
        """使番從居城跑到某城要幾天；當天能到為 0。"""
        rule = REALM["intel"]
        return min(rule["max_delay"], int(self.distance[home or faction.home][city] / (rule["courier"] * (1 + faction.bonus.get("courier", 0)))))

    def rides(self, faction):
        """（{城: 使番的天數}, [天數相同的城]）。"""
        today = self.day, faction.home, faction.bonus.get("courier", 0)
        stamp, key, before = self.ridden.get(faction.id, (None, None, None))
        if stamp == today:
            return before
        beacons = tuple([c.id for c in self.cities.values() if c.owner == faction.id and "vision" in c.fx])
        silent = self.silent(faction) if self.ringed else frozenset()
        if key == (*today[1:], beacons, silent):
            self.ridden[faction.id] = today, key, before
            return before
        rule = REALM["intel"]
        late = rule["siege"] if faction.home in silent else 0
        days = {c: min(rule["max_delay"], self.ride(faction, c) + late) for c in self.cities}
        for c in beacons:
            days[c] = max(0, days[c] - 1)
        days.update(dict.fromkeys(silent, rule["max_delay"]))
        days[faction.home] = 0
        rings = [set() for _ in range(rule["max_delay"] + 1)]
        for c, n in days.items():
            rings[n].add(c)
        self.ridden[faction.id] = today, (*today[1:], beacons, silent), (days, rings)
        return days, rings

    def addressee(self, faction, order):
        """軍令要送給哪支部隊：（部隊 id, 所在地點）。部隊已經覆沒、消息還沒傳回時，使番仍往最後的所在地去。"""
        aimed = order["type"] in TO_SQUAD
        name = order.get("squad" if aimed else "army")
        try:
            army = faction.squad(name)[0] if aimed else faction.army(name)
            return army.id, (army.road["from"], army.road["to"]) if army.road else (army.city,)
        except RuleError:
            for page in self.diary:
                for aid, spots in page.places.get(faction.id, {}).items():
                    if any(s["id"] == name for s in page.views[aid]["squads"]) if aimed else aid == name:
                        return aid, spots
            raise

    def dispatch(self, faction, order):
        """派使番送軍令。當天能到就回傳 False，由呼叫者立刻執行。"""
        aid, spots = self.addressee(faction, order)
        kind, delays = order["type"], self.rides(faction)[0]
        days = min(delays[c] for c in spots)
        if not days:
            if faction.couriers:
                self.supersede(faction, aid, kind, self.day)
            return False
        try:
            json.dumps(order, allow_nan=False)
        except ValueError:
            raise RuleError("軍令含有無效的數值") from None
        if kind == "move" and self.intercepted(faction, aid, spots[-1], order.get("to")):
            days += 1
        faction.couriers.append({"arrive": self.day + days, "sent": self.day, "order": order, "army": aid})
        return True

    @staticmethod
    def supersede(faction, aid, kind, sent):
        """新的軍令先到，路上較早發出的同類軍令作廢。"""
        faction.couriers = [c for c in faction.couriers if not (c["army"] == aid and c["order"]["type"] == kind and c["sent"] < sent)]

    def couriers_arrive(self, faction):
        """今天送達的軍令；情勢已經改變而無法執行時，只會收到一則消息。"""
        due = [c for c in faction.couriers if c["arrive"] <= self.day]
        if not due:
            return
        faction.couriers = [c for c in faction.couriers if c["arrive"] > self.day]
        for letter in due:
            order = letter["order"]
            self.supersede(faction, letter["army"], order["type"], letter["sent"])
            try:
                getattr(self, "order_" + order["type"])(faction, order)
            except RuleError as err:
                self.event("undelivered", f"第 {letter['sent']} 天發給 {letter['army']} 的軍令（{order['type']}）送達時已無法執行：{err}",
                           [faction.id], faction=faction.id, order=order["type"], target=letter["army"], private=True)

    def intercepted(self, faction, aid, place, target, fake=False):
        """使番途經敵國的城時可能被截獲：對方得知這支部隊的去向，軍令則改派人重送而多花一天。"""
        rule, here = REALM["intel"], faction.home
        step, captors = self.paths["any"][1], []
        while here != place:
            here = step[here][place]
            owner = self.cities[here].owner
            if owner and owner != faction.id and not self.friendly(owner, faction.id):
                captors.append((owner, here))
        if not captors or not isinstance(target, str) or target not in self.cities:
            return False
        army = next((a for a in faction.armies if a.id == aid), None)
        if not army or self.rng.random() >= min(rule["intercept_max"], rule["intercept"] * len(captors)):
            return False
        captor, spot = self.rng.choice(captors)
        self.factions[captor].stats["fooled" if fake else "intercepts"] += 1
        self.event("intercept", f"{self.name(captor)}截獲{faction.name}的使番：「{army.name}」（{army.soldiers} 人）奉命前往{self.cities[target].name}",
                   [captor], city=spot, faction=faction.id, by=captor, army=aid, to=target, soldiers=army.soldiers, source="courier", private=True, fake=fake)
        return True

    def overheard(self, faction, order, fake=False):
        """探聽中的他國細作，可能探得剛下達的移動軍令：居城的聽得到全國的，其他城的只聽得到城內部隊的。被收買的細作送回假的去向。

        fake：這是假軍令，聽到的人分不出來。
        """
        aid, target = order.get("army"), order.get("to")
        army = next((a for a in faction.armies if a.id == aid), None)
        if not army or army.city == target:
            return
        for other in self.factions.values():
            if not other.alive or not other.spies:
                continue
            place = next((c for c in (faction.home, army.city) if c and other is not faction and other.spies.get(c, {}).get("inside")
                          and other.spies[c]["act"] == "listen" and other.spies[c]["heard"].get(aid) != target), None)
            if not place:
                continue
            spy = other.spies[place]
            spy["heard"][aid] = target                      # 同一道軍令只有一次機會
            if self.rng.random() >= abs(self.insider(other.id, place, "leak")):
                continue
            goal, men = target, army.soldiers
            if spy["lie"]:
                goal = spy.get("decoy") or self.rng.choice([c for c in self.cities if self.cities[c].owner == other.id] or [target])
                men = max(1, round(men * spy["lie"]))
            other.stats["fooled" if fake or spy["lie"] else "intercepts"] += 1
            self.event("intercept", f"{other.name}的細作在{self.cities[place].name}探得軍令：{faction.name}的「{army.name}」（{men} 人）將前往{self.cities[goal].name}",
                       [other.id], city=place, faction=faction.id, by=other.id, army=aid, to=goal, soldiers=men, source="spy", private=True,
                       fake=bool(fake or spy["lie"]))

    def order_decoy(self, faction, order):
        """假軍令：部隊不會真的動，但探聽的細作與截獲使番的敵國會信以為真。"""
        army = faction.army(order.get("army"))
        target = lookup(self.cities, order.get("to"), "目的地 to")
        if faction.gold < REALM["intel"]["decoy"]:
            raise RuleError("資金不足以散布假軍令")
        self.pay(faction, REALM["intel"]["decoy"])
        spots = (army.road["from"], army.road["to"]) if army.road else (army.city,)
        if min(self.rides(faction)[0][c] for c in spots):
            self.intercepted(faction, army.id, spots[-1], target, fake=True)
        self.overheard(faction, order, fake=True)

    def outdated(self, faction, order):
        """指令所指的部隊或城還有消息沒傳到居城；根據舊消息下令而失敗，不算玩家寫錯。"""
        if order["type"] in DISPATCHED:
            try:
                units = self.addressee(faction, order)[0], order.get("to")      # merge、transfer 的另一支部隊也算
            except RuleError:
                return False
            return bool(self.diary) and any(late for known, late in self.own_reports(faction) if known in units)
        cid = order.get("city")
        if not faction.book or not isinstance(cid, str) or cid not in self.cities:
            return False
        believed = faction.book[cid][0]
        if believed is None:            # 從來沒看過，談不上消息過時
            return False
        return believed != relation(faction.id, self.cities[cid].owner) or believed == "me" and self.rides(faction)[0][cid] > 0

    # ---------------------------------------------------------------- 居城
    def order_home(self, faction, order):
        """遷移居城：大名啟程，抵達之後使番改由新的居城出發。"""
        rule = REALM["intel"]["move"]
        city = self.supply_city(faction, lookup(self.cities, order.get("city"), "城池 city"))
        if city.id == faction.home:
            raise RuleError("已經是居城")
        if self.day < faction.moved_home + rule["days"]:
            raise RuleError(f"遷移居城後 {rule['days']} 天內不能再遷")
        if city.loyalty < rule["loyalty"]:
            raise RuleError(f"{city.name}的民忠不到 {rule['loyalty']}，不能作為居城")
        if faction.gold < rule["cost"]:
            raise RuleError("資金不足以遷移居城")
        self.pay(faction, rule["cost"])
        faction.moved_home = self.day
        faction.moving = {"to": city.id, "arrive": self.day + max(1, self.rides(faction)[0][city.id])}

    def reach_home(self, faction):
        """大名抵達新的居城；半路上那座城丟了就作罷。"""
        plan = faction.moving
        if not plan or plan["arrive"] > self.day:
            return
        faction.moving = None
        if self.cities[plan["to"]].owner == faction.id:
            old, faction.home = faction.home, plan["to"]
            self.event("home", f"{faction.name}將居城由{self.cities[old].name}遷往{self.cities[faction.home].name}", [faction.id],
                       faction=faction.id, city=faction.home)

    def flee_home(self, faction):
        """居城失守：移往最近的我方城池。"""
        left = [c.id for c in self.cities.values() if c.owner == faction.id]
        if left:
            old, faction.home = faction.home, min(left, key=lambda c: (self.distance[faction.home][c], c))
            self.event("home", f"{faction.name}失去居城{self.cities[old].name}，退往{self.cities[faction.home].name}", [faction.id],
                       faction=faction.id, city=faction.home)

    # ---------------------------------------------------------------- 虛實
    def order_guise(self, faction, order):
        """虛張聲勢或偃旗息鼓：影響敵人遠望時估計的人數。"""
        army = faction.army(order.get("army"))
        army.guise = lookup(GUISES, order.get("as"), "虛實 as")

    def ghosts(self, faction):
        """相信中的虛報敵軍；欄位與順序都和遠望到的部隊相同，光看資料分不出真假。"""
        return [{"id": g["id"], "name": g["name"], "city": None, "road": dict(g["road"], done=round(g["road"]["done"], 2)),
                 "destination": None, "route": None, "retreating": False, "formation": None, "pace": None, "guise": None, "siege_mode": None,
                 "works": 0.0, "inside": 0.0, "leader": None, "at_sea": g["road"]["kind"] == "sea", "ships": {}, "hired": 0, "speed": g["speed"],
                 "soldiers": g["men"], "power": round(g["men"] * REALM["intel"]["typical"], 1), "siege": None, "food": None, "max_food": None,
                 "squads": [], "detail": 1, "faction": g["as"]} for g in faction.ghosts]

    def haunt(self, faction):
        """虛報的敵軍過一天：看似緩緩逼近；附近有斥候或細作就會被識破，日子久了也不攻自破。"""
        if not faction.ghosts:
            return
        levels, patrol = self.outlook(faction)
        kept = []
        for ghost in faction.ghosts:
            road = ghost["road"]
            road["done"] = min(road["length"] * 0.8, road["done"] + ghost["speed"] * 0.7)
            if road["from"] in patrol or road["to"] in patrol or levels.get(road["from"], 0) >= 2:
                self.event("exposed", f"斥候查明「{ghost['name']}」並不存在，是{self.name(ghost['by'])}散布的假消息", [faction.id],
                           faction=ghost["by"], by=faction.id, city=road["to"], army=ghost["id"], private=True)
            elif ghost["until"] > self.day:
                kept.append(ghost)
        faction.ghosts = kept

    def forge(self, faction, victim, city, order):
        """偽報成功：讓城主以為有大軍正在逼近。as 可以嫁禍給別國。"""
        rule = REALM["intel"]["forge"]
        blamed = order.get("as")
        blamed = blamed if isinstance(blamed, str) and blamed in self.factions and blamed != victim.id and self.factions[blamed].alive else faction.id
        men = order.get("men", rule["men"][1] // 2)
        men = int(min(rule["men"][1], max(rule["men"][0], men))) if isinstance(men, (int, float)) and men == men else rule["men"][0]
        source = self.factions[blamed]
        start = min((n for n in city.neighbors if self.cities[n].owner != victim.id), default=None,
                    key=lambda n: (self.cities[n].owner != blamed, city.roads[n] == "sea", city.neighbors[n], n))
        if start is None:
            return
        road = {"from": start, "to": city.id, "done": 0.5, "length": city.neighbors[start], "kind": city.roads[start]}
        victim.ghosts.append({"id": f"{blamed}-{source.next_army}", "name": f"第{source.next_army}隊", "as": blamed, "by": faction.id,
                              "road": road, "speed": min([a.speed for a in source.armies], default=3.0), "men": round(men, -2), "until": self.day + rule["days"]})
        victim.ghosts = victim.ghosts[-rule["most"]:]
        source.next_army += 1
        victim.stats["fooled"] += 1

    # ---------------------------------------------------------------- 細作
    @staticmethod
    def spy_limit(faction):
        rule = REALM["intel"]["spy"]
        return rule["limit"] + faction.count.get("me", 0) // rule["per"] + faction.bonus.get("spies", 0)

    def order_spy(self, faction, order):
        """派細作去一座城執行 MISSIONS 的任務，或命令已在城內的細作改做別的任務；recall 召回。"""
        rule, act = REALM["intel"]["spy"], lookup(SPY_ACTS, order.get("act", "scout"), "細作 act")
        city = self.cities[lookup(self.cities, order.get("city"), "城池 city")]
        spy = faction.spies.get(city.id)
        if act == "recall":
            if not spy:
                raise RuleError(f"{city.name}沒有我方細作")
            del faction.spies[city.id]
            if spy["lie"]:
                self.event("spy", f"{faction.name}召回{city.name}的細作，查明他早已被{self.name(spy['by'])}收買", [faction.id],
                           faction=faction.id, by=spy["by"], city=city.id, turned=True, private=True)
            return
        if spy and (spy["act"] == act or not spy["inside"] or act == "scout"):
            raise RuleError(f"已有細作在{city.name}或正在途中")
        if (city.owner == faction.id) != (act == "guard"):
            raise RuleError("自己的城只能派目付 guard" if act != "guard" else "目付只能派在自己的城")
        if not spy and len(faction.spies) >= self.spy_limit(faction):
            raise RuleError(f"細作人數已達上限 {self.spy_limit(faction)}")
        bases = [c.id for c in self.cities.values() if c.owner == faction.id]
        if not bases:                                   # 指令依序執行，輪到這一國之前城池可能已經易主
            raise RuleError("沒有城池可以派出細作")
        if faction.gold < rule[act]:
            raise RuleError("資金不足以派出細作")
        self.pay(faction, rule[act])
        if spy:                                         # 改做別的任務：要重新經營
            spy.update(act=act, since=self.day, heard={})
            return
        faction.stats["spies"] += 1
        start = min(self.distance[c][city.id] for c in bases)
        faction.spies[city.id] = {"act": act, "arrive": self.day + 1 + int(start / rule["speed"]), "inside": False, "since": None, "lie": None, "by": None, "heard": {}}

    def vigilance(self, faction, city):
        """城內的警戒：奉行所、忍者、忍術與目付。"""
        rule, owner = REALM["intel"]["spy"], self.factions.get(city.owner)
        if not owner:
            return 0.0
        ninja = any(a.stealth for a in self.armies_in(city.id, owner.id))
        return city.fx.get("guard", 0) + rule["ninja"] * ninja + owner.bonus.get("watch", 0) + self.insider(owner.id, city.id, "watch")

    def spies_at_work(self):
        """細作抵達、執行任務：可能被捕；有些被捕的人會被收買，繼續送回假消息。"""
        rule = REALM["intel"]["spy"]
        for faction in self.alive():
            for cid, spy in list(faction.spies.items()):
                city = self.cities[cid]
                if spy["inside"] and spy["act"] == "scout" or (city.owner == faction.id) != (spy["act"] == "guard"):
                    del faction.spies[cid]              # 探查完畢，或城已易主
                    continue
                if spy["lie"] and spy["by"] != city.owner:              # 收買他的人已經丟了這座城
                    spy.update(lie=None, by=None, decoy=None)
                if spy["arrive"] > self.day or spy["lie"]:
                    continue
                if spy["act"] == "guard":
                    spy.update(inside=True, since=spy["since"] or self.day)
                    continue
                guard = self.vigilance(faction, city)
                if spy["inside"]:
                    risk = (rule["risk"] + rule["alert"] * guard) * MISSIONS[spy["act"]]["risk"]
                else:
                    risk = 1 - min(0.95, max(0.1, rule["chance"] + faction.bonus.get("plot", 0) - guard)) if city.owner else 0.0
                    spy["since"] = self.day
                spy["inside"] = True
                if city.owner and self.rng.random() < risk:
                    self.catch(faction, city, spy)
                elif city.owner and spy["act"] in ("sabotage", "sow"):
                    self.corrupt(faction, city, spy["act"])

    def corrupt(self, faction, city, act):
        """破壞與離間：每天一點一點地損害這座城，偶爾會被城主察覺有異。"""
        def much(kind):
            return self.insider(faction.id, city.id, kind)
        if act == "sabotage":
            city.stores = max(0.0, city.stores - much("stores"))
            city.defense = max(1.0, city.defense - city.max_defense * much("defense"))
            if city.project and self.rng.random() < much("delay"):
                city.project[1] += 1
        else:
            city.loyalty = max(0.0, city.loyalty - much("loyalty"))
            for army in self.armies_in(city.id, city.owner):
                for squad in army.squads:
                    if not squad.flag("fearless"):
                        squad.morale = max(1.0, squad.morale - much("morale"))
        if self.rng.random() < REALM["intel"]["spy"]["trace"]:
            self.event("trace", f"{city.name}有人暗中" + ("破壞，糧倉與城牆受損" if act == "sabotage" else "散布流言，人心浮動"), [city.owner],
                       faction=city.owner, city=city.id, act=act, private=True)

    def turned(self, faction):
        """我方收買、正在替我方送假消息的他國細作。"""
        return [{"city": c, "faction": other.id, "act": spy["act"], "as": "large" if spy["lie"] > 1 else "small", "to": spy.get("decoy")}
                for other in self.alive() for c, spy in other.spies.items() if spy["lie"] and self.cities[c].owner == faction.id]

    def order_feed(self, faction, order):
        """指示收買來的細作要送回什麼假消息：誇大還是縮小，以及我方部隊的假去向。"""
        city = self.cities[lookup(self.cities, order.get("city"), "城池 city")]
        owner = self.factions.get(order.get("from")) if isinstance(order.get("from"), str) else None
        spy = owner and owner.spies.get(city.id)
        if city.owner != faction.id or not spy or not spy["lie"]:
            raise RuleError(f"{city.name}沒有收買到這一國的細作")
        if order.get("as") is not None:
            spy["lie"] = REALM["intel"]["spy"]["lie"][TALES[lookup(TALES, order["as"], "假消息 as")]]
        if order.get("to") is not None:
            spy["decoy"] = lookup(self.cities, order["to"], "假的去向 to")

    def catch(self, faction, city, spy):
        rule, owner = REALM["intel"]["spy"], self.factions[city.owner]
        owner.stats["caught"] += 1
        turned = self.rng.random() < rule["turn"] + owner.bonus.get("watch", 0)
        if turned:                                      # 反間：對方以為細作安然無恙
            spy.update(lie=rule["lie"][self.rng.random() < 0.5], by=owner.id)
        else:
            del faction.spies[city.id]
        who = [owner.id] if turned else [owner.id, faction.id]
        self.confessions.setdefault(owner.id, []).append((faction.id, city.id))
        self.event("spy", f"{owner.name}在{city.name}捕獲{faction.name}的細作" + ("，並收買為反間" if turned else ""), who,
                   faction=faction.id, by=owner.id, city=city.id, turned=turned, private=True)
