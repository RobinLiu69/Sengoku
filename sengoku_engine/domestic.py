"""內政與外交：軍餉、兵糧、民忠、一揆、建築、研究、盟約、調略，以及寒暑對部隊的影響。"""
from __future__ import annotations

from .catalog import RULES
from .climate import date
from .model import RuleError
from .realm import BUILDINGS, HARVESTS, PACES, PACTS, PLOTS, REALM, SEASONS, TECHS


class Domestic:
    """Match 的一部分：日終結算、外交與調略。"""

    # ---------------------------------------------------------------- 盟約
    def friendly(self, a, b):
        """兩國之間有停戰或同盟。"""
        return bool(a and b) and b in self.factions[a].pacts

    def allied(self, a, b):
        return self.friendly(a, b) and self.factions[a].pacts[b]["kind"] == "alliance"

    def shelter(self, army):
        """部隊停在我方或盟國的城內，可以補給與休息。"""
        owner = self.cities[army.city].owner if army.city else None
        return owner is not None and (owner == army.side or self.allied(army.side, owner))

    def part_ways(self, one, two):
        """同盟到期：此時駐在對方城裡的部隊，已經在城牆之內。"""
        self.estranged.add(frozenset((one.id, two.id)))
        for guest, host in ((one, two), (two, one)):
            for army in guest.armies:
                if army.city and self.cities[army.city].owner == host.id:
                    army.inside = 1.0

    def diplomacy(self):
        """下令之後：到期的盟約失效，雙方都提議同一種盟約就成立。"""
        alive = self.alive()
        total, owned = len(self.cities), self.domains()[0]
        hegemons = {f.id for f in alive if len(owned[f.id]) >= REALM["hegemon"] * total}
        for faction in alive:
            for other, pact in list(faction.pacts.items()):
                over = faction.id in hegemons or other in hegemons or len(alive) <= 2 or not self.factions[other].alive
                if not over and pact["until"] >= self.day:
                    continue
                del faction.pacts[other]
                partner = self.factions[other]
                if pact["kind"] == "alliance":
                    self.part_ways(faction, partner)
                if partner.pacts.pop(faction.id, None) and partner.alive:
                    self.event("pact", f"{faction.name}與{partner.name}的{PACTS[pact['kind']]['name']}失效", [faction.id, other],
                               faction=faction.id, by=other, act="end", kind=pact["kind"])
            faction.offers = {o: x for o, x in faction.offers.items() if x["until"] >= self.day and self.factions[o].alive}
        if len(alive) <= 2:
            return
        for faction in alive:
            for other, offer in list(faction.offers.items()):
                partner = self.factions[other]
                back = partner.offers.get(faction.id)
                if not back or back["kind"] != offer["kind"] or max(offer["arrive"], back["arrive"]) > self.day or {faction.id, other} & hegemons:
                    continue
                kind, limit = offer["kind"], REALM["max_pacts"][offer["kind"]]
                del faction.offers[other], partner.offers[faction.id]
                if any(sum(p["kind"] == kind for o, p in f.pacts.items() if o not in (faction.id, other))
                       >= limit + (f.bonus.get("truces", 0) if kind == "truce" else 0) for f in (faction, partner)):
                    for f in (faction, partner):
                        self.problem(f.id, f"{PACTS[kind]['name']}未成立：有一方的{PACTS[kind]['name']}已達上限")
                    continue
                until = self.day + min(offer["days"], back["days"])
                faction.pacts[other] = {"kind": kind, "until": until}
                partner.pacts[faction.id] = {"kind": kind, "until": until}
                self.event("pact", f"{faction.name}與{partner.name}締結{PACTS[kind]['name']}，至第 {until} 天", [faction.id, other],
                           faction=faction.id, by=other, act="sign", kind=kind, until=until)

    def gifts_arrive(self):
        """使者送到的金米；收禮的國家已經滅亡就原封帶回。"""
        due, self.gifts = [g for g in self.gifts if g[0] <= self.day], [g for g in self.gifts if g[0] > self.day]
        for _, giver, taker, gold, rice in due:
            faction = self.factions[taker if self.factions[taker].alive else giver]
            faction.gold, faction.rice = faction.gold + gold, faction.rice + rice

    # ---------------------------------------------------------------- 調略
    def persuasion(self, faction, city):
        """勸降成功率：看雙方威信、民忠與兵臨城下的程度。居城、有守軍或民忠高的城絕不投降；去勸之前最好先查清楚。"""
        if city.owner and (city.loyalty >= PLOTS["persuade"]["loyalty"] or city.id == self.factions[city.owner].home or self.guards(city)):
            return 0.0
        chance = PLOTS["persuade"]["chance"] + faction.bonus.get("persuade", 0) - city.fx.get("guard", 0)
        chance += max([a.leader.trait("persuade") for a in faction.armies if a.leader], default=0)
        chance += faction.standing * REALM["prestige"]["persuade"]
        chance += PLOTS["persuade"]["siege"] * self.occupied(self.armies_in(city.id, faction.id)) + PLOTS["persuade"]["hungry"] * (city.stores <= 0)
        if city.owner:
            chance += (PLOTS["persuade"]["loyalty"] - city.loyalty) * 0.01
            chance -= self.factions[city.owner].standing * REALM["prestige"]["persuade"]
        return min(0.9, max(0.02, chance))

    def persuade(self, faction, city):
        """勸降：成功時城池直接歸順，城防、建築都保留。"""
        victim, done = self.factions.get(city.owner), self.rng.random() < self.persuasion(faction, city)
        if done:
            defense, stores = city.defense, city.stores
            if victim:
                victim.stats["fallen"] += 1
                victim.fallen_by = faction.id
                victim.esteem(REALM["prestige"]["turned"])
            self.hand_over(city, faction.id, max(50.0, city.loyalty))
            city.defense, city.stores = min(defense, float(city.max_defense)), min(stores, city.max_stores)
            faction.stats["persuaded"] += 1
        self.event("plot", f"{faction.name}勸降{city.name}" + (f"（{victim.name}）" if victim else "") + f"，{'開城歸順' if done else '遭到拒絕'}",
                   [faction.id, *([victim.id] if victim else [])], city=city.id, faction=faction.id, act="persuade", success=done,
                   **({"by": victim.id} if victim else {}))

    def scheme(self, faction, city, act, order):
        if act == "persuade":
            self.persuade(faction, city)
            return
        plot, victim = PLOTS[act], self.factions[city.owner]
        chance = plot["chance"] + faction.bonus.get("plot", 0) - city.fx.get("guard", 0) + faction.standing * REALM["prestige"]["plot"]
        chance += max([a.leader.trait("plot") for a in faction.armies if a.leader], default=0)
        chance -= 0.2 if any(a.stealth for a in self.armies_in(city.id, victim.id)) else 0
        chance += 0.15 if any(a.stealth for a in self.armies_in(city.id, faction.id)) else 0
        chance += self.insider(faction.id, city.id, "plot")
        chance -= 0 if self.informed(faction, city) else REALM["intel"]["unknown"]["plot"]
        done = self.rng.random() < min(0.95, max(0.05, chance))
        if done:
            faction.stats["plots"] += 1
            if act == "incite":
                city.loyalty = max(0.0, city.loyalty - plot["loyalty"])
            elif act == "arson":
                victim.rice -= min(plot["limit"], victim.rice * plot["rice"])
                city.stores /= 2
            elif act == "traitor":
                city.defense = max(1.0, city.defense - city.max_defense * plot["defense"])
            elif act == "rumor":
                for army in self.armies_in(city.id, victim.id):
                    for squad in army.squads:
                        if not squad.flag("fearless"):
                            squad.morale = max(1.0, squad.morale - plot["morale"])
            elif act == "forge":
                self.forge(faction, victim, city, order)
        unseen = act == "forge" and done                # 偽報得手時，對方渾然不覺
        self.event("plot", f"{faction.name}對{victim.name}的{city.name}施展{plot['name']}，{'得手' if done else '失敗'}",
                   [faction.id] if unseen else [faction.id, victim.id], city=city.id, faction=faction.id, by=victim.id, act=act, success=done,
                   **({"private": True} if unseen else {"veil": f"{victim.name}的{city.name}遭人{plot['name']}"} if done else {}))

    # ---------------------------------------------------------------- 歲入
    def domains(self):
        """一次掃過全國，回傳（{國家: [城池 id]}, {國家: 每日收入}, {國家: 今日農產}）；城被敵軍控制時沒有收入。"""
        owned = {fid: [] for fid in self.factions}
        income, farm = dict.fromkeys(self.factions, 0), dict.fromkeys(self.factions, 0.0)
        season, climate = SEASONS[date(self.day)[1]]["farm"], self.climate
        crop = {region: season * HARVESTS[kind]["farm"] for region, kind in climate.harvest.items()}
        blockades, garrison = self.blockades(), self.garrison
        for city in self.cities.values():
            owner = city.owner
            if owner:
                owned[owner].append(city.id)
                if city.id not in garrison or not self.besieged(city.id, owner):
                    income[owner] += city.income
                    if city.id in blockades:
                        rule = REALM["blockade"]
                        for fid, share in blockades[city.id].items():
                            income[owner] -= round(city.income * rule["cut"] * share)
                            income[fid] += round(city.base_income * rule["toll"] * share)
                    farm[owner] += city.farm * crop[city.region]
        return owned, income, {fid: round(rice) for fid, rice in farm.items()}

    def blockades(self):
        """海上封鎖：{港口城: {封鎖的國家: 程度 0~1}}。巡航的部隊要全隊搭自己的船；多國封鎖同一港時依人數分配。"""
        found = {}
        for faction in self.factions.values():
            for army in faction.armies:
                if army.pace != "patrol" or not army.at_sea or army.hired:
                    continue
                for cid in (army.road["from"], army.road["to"]):
                    owner = self.cities[cid].owner
                    if owner and owner != faction.id and not self.friendly(owner, faction.id):
                        row = found.setdefault(cid, {})
                        row[faction.id] = row.get(faction.id, 0) + army.soldiers / REALM["blockade"]["scale"]
        for cid, row in found.items():
            total = max(1.0, sum(row.values()))
            found[cid] = {fid: share / total for fid, share in row.items()}
        return found

    @staticmethod
    def tax_rate(faction):
        return REALM["tax"][faction.tax]["rate"] if faction else 1.0

    def income(self, fid):
        return self.domains()[1][fid]

    @staticmethod
    def upkeep(faction):
        """每日軍餉：全軍（含裝備）原價的固定比例。"""
        return round(faction.value * RULES["upkeep"] * (1 + faction.bonus.get("upkeep", 0)))

    def realm_of(self, faction, owned=None):
        """該國的城池。owned：已經由 domains() 算好的城池 id，不必再掃過全國。"""
        return self.owned(faction.id) if owned is None else [self.cities[c] for c in owned]

    def study(self, faction, owned=None):
        """每日研究點。"""
        points = REALM["research"] + sum([c.research for c in self.realm_of(faction, owned)])
        return points * (1 + faction.bonus.get("research", 0))

    def learn(self, faction, owned=None):
        """累積研究點，夠了就依序完成研究；前置技術會自動先研究。"""
        faction.knowledge += self.study(faction, owned)
        while True:
            faction.queue = [t for t in faction.queue if t not in faction.techs]
            if not faction.queue:
                return
            tech = faction.queue[0]
            while missing := [n for n in TECHS[tech]["needs"] if n not in faction.techs]:
                tech = missing[0]
            if faction.knowledge < TECHS[tech]["cost"]:
                return
            faction.knowledge -= TECHS[tech]["cost"]
            faction.techs.append(tech)
            faction.recount()
            for city in self.owned(faction.id):
                city.rebuild(faction.bonus)
            self.event("tech", f"{faction.name}研究完成「{TECHS[tech]['name']}」", [faction.id], faction=faction.id, tech=tech)

    # ---------------------------------------------------------------- 日終
    def end_of_day(self):
        owned, income, farm = self.domains()
        unrest = {}
        self.collect_tolls()
        for faction in self.alive():
            self.uphold(faction, owned[faction.id])
            faction.traded = faction.plotted = 0
            faction.visited.clear()
            faction.gold += income[faction.id]
            faction.rice += farm[faction.id]
            due = self.upkeep(faction)
            unpaid = max(0, due - faction.gold) / due if due else 0
            faction.gold = max(0, faction.gold - due)
            if unpaid:
                self.event("unpaid", f"{faction.name}付不出軍餉（缺 {unpaid:.0%}），士兵逃散", [faction.id],
                           faction=faction.id, private=True)
            hungry = False
            for army in faction.armies:
                hungry |= self.provision(faction, army, unpaid)
            self.sweep(faction)
            self.learn(faction, owned[faction.id])
            unrest[faction.id] = -1.0 * bool(unpaid) - 1.5 * hungry
        self.locate()
        for city in self.cities.values():
            self.tend(city, unrest.get(city.owner, 0))

    def collect_tolls(self):
        """記錄海上封鎖抽得的帆別錢；金額已計入 domains() 的收入。"""
        for cid, row in self.blockades().items():
            city, rule = self.cities[cid], REALM["blockade"]
            if self.besieged(cid, city.owner):
                continue
            for fid, share in row.items():
                toll = round(city.base_income * rule["toll"] * share)
                self.factions[fid].stats["tolls"] += toll
                self.event("blockade", f"{self.name(fid)}封鎖{city.name}的港口，抽得帆別錢 {toll} 金", [fid, city.owner],
                           city=cid, faction=fid, by=city.owner, gold=toll)

    def uphold(self, faction, owned=None):
        """威信每日往基準值回復；領有京都時持續上升。影響士氣上限的整數部分改變時，重新計算全軍。"""
        rule = REALM["prestige"]
        goal = rule["start"] + faction.bonus.get("prestige", 0)
        gap = goal - faction.prestige
        faction.esteem(min(rule["drift"], max(-rule["drift"], gap)))
        if any([c.trait == "capital" for c in self.realm_of(faction, owned)]):
            faction.esteem(rule["capital"])
        if round(faction.standing * rule["morale"]) != faction.uplift:
            faction.recount()

    def provision(self, faction, army, unpaid):
        """一支部隊過一天：吃飯、休息、欠餉逃兵、寒暑、駐地訓練。回傳國庫是否缺糧。"""
        army.stock(faction.bonus.get("food", 0))
        if army.moved:
            army.works = 0.0
        elif army.pace == "fortify" and not army.at_sea:
            diggers = (army.diggers / max(1, army.soldiers) - 1) / 2
            army.works = min(1.0, army.works + RULES["works"]["daily"] * (1 + faction.bonus.get("works", 0) + diggers))
        home, hungry = self.shelter(army) and army.city not in self.encircled, False
        ration = army.soldiers * RULES["ration"]
        army.food = min(army.food, army.max_food)
        if home:                        # 吃國庫的米，並把隨身兵糧補滿
            days = army.max_food - army.food + 1
            fed = min(days, faction.rice / ration) if ration else days
            faction.rice = max(0.0, faction.rice - fed * ration)
            hungry = fed < 1
            army.food = min(army.max_food, max(0, int(army.food - 1 + fed + 1e-9)))
        else:
            army.food = max(0, army.food - 1)
        if army.food == 0:
            self.event("starving", f"{faction.name}「{army.name}」斷糧", [faction.id], faction=faction.id,
                       army=army.id, private=True)
        city = self.cities[army.city] if army.city else None
        at = city or self.cities[army.road["from"] if army.road["done"] * 2 < army.road["length"] else army.road["to"]]
        temperature, cold = self.climate.temperature[at.region], RULES["cold"]
        freezing = not home and temperature < cold["below"]
        sweating = army.moved and temperature > RULES["heat"]["above"]
        gain = city.rest if home else RULES["rest_field"]
        frozen = 0
        for squad in army.squads:
            if unpaid:
                faction.stats["deserted"] += squad.lose(RULES["desertion"] * unpaid)
            if freezing and not squad.flag("cold_proof") and squad.soldiers:
                frozen += squad.lose(cold["loss"])
                squad.morale = max(1.0, squad.morale - cold["morale"] - RULES["rest_field"])
            if army.food == 0 and squad.soldiers:
                faction.stats["starved"] += squad.lose(RULES["starve_loss"])
                squad.morale = max(1.0, squad.morale - RULES["starve_morale"])
            elif army.pace == "forced" and army.moved:
                squad.morale = max(1.0, squad.morale - PACES["forced"]["morale"])
            elif sweating:
                squad.morale = max(1.0, squad.morale - RULES["heat"]["morale"])
            else:
                squad.morale = min(float(squad.max_morale), squad.morale + gain)
            if home and city.fx.get("training") and city.owner == faction.id:
                squad.training = max(squad.training, min(80.0, squad.training + 1))
        if frozen:
            faction.stats["frozen"] += frozen
            self.event("frozen", f"{faction.name}「{army.name}」受凍，損失 {frozen} 人（氣溫 {temperature}°C）", [faction.id],
                       faction=faction.id, army=army.id, private=True)
        return hungry

    def tend(self, city, unrest):
        """一座城過一天：民忠、一揆、徵兵上限、修復、建築進度、存糧與歲入。"""
        rule = REALM["loyalty"]
        faction = self.factions.get(city.owner)
        besieged = city.id in self.garrison and self.besieged(city.id, city.owner)
        if faction:
            change = rule["recover"] if city.loyalty < rule["goal"] else 0.0
            change += REALM["tax"][faction.tax]["loyalty"] + unrest - 0.5 * besieged
            change += city.fx.get("loyalty", 0) + city.kind.get("loyalty", 0) + faction.bonus.get("loyalty", 0)
            change += faction.standing * REALM["prestige"]["loyalty"]
            city.loyalty = min(100.0, max(0.0, city.loyalty + change))
            if city.loyalty < rule["revolt"] and self.rng.random() < rule["chance"]:
                self.revolt(city, faction)
                faction = self.factions.get(city.owner)
        bonus = faction.bonus if faction else {}
        city.recruit_left = city.recruit
        if not besieged:
            city.dam = 0.0
            city.defense = min(float(city.max_defense), city.defense + city.max_defense * REALM["repair"])
            city.stores = min(city.max_stores, city.stores + 2)
            if city.project:
                city.project[1] -= 1
                if city.project[1] <= 0:
                    self.finish_building(city, faction)
        city.economy(bonus, self.tax_rate(faction))

    def finish_building(self, city, faction):
        key, city.project = city.project[0], None
        city.buildings.append(key)
        city.rebuild(faction.bonus)
        faction.stats["built"] += 1
        self.event("built", f"{faction.name}在{city.name}建成{BUILDINGS[key]['name']}", [faction.id], city=city.id,
                   faction=faction.id, building=key)

    def revolt(self, city, faction):
        """一揆：沒有我方部隊鎮守就脫離統治；有部隊則鎮壓，但雙方都有損失。"""
        guards = self.armies_in(city.id, faction.id)
        faction.stats["revolts"] += 1
        if guards:
            lost = sum(s.lose(0.04) for a in guards for s in a.squads)
            self.sweep(faction)
            self.locate()
            city.loyalty += 15
            self.event("revolt", f"{city.name}爆發一揆，{faction.name}駐軍鎮壓，損失 {lost} 人", [faction.id], city=city.id,
                       faction=faction.id, lost=lost, success=False)
        else:
            self.hand_over(city, None, REALM["loyalty"]["neutral"])
            self.event("revolt", f"{city.name}爆發一揆，脫離{faction.name}獨立", [faction.id], city=city.id, faction=faction.id,
                       success=True)


