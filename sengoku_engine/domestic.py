"""內政與外交：軍餉、兵糧、民忠、一揆、建築、研究、盟約、調略，以及寒暑對部隊的影響。"""
from __future__ import annotations

from .catalog import RULES
from .climate import date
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
                if not back or back["kind"] != offer["kind"] or {faction.id, other} & hegemons:
                    continue
                kind, limit = offer["kind"], REALM["max_pacts"][offer["kind"]]
                del faction.offers[other], partner.offers[faction.id]
                if any(sum(p["kind"] == kind for o, p in f.pacts.items() if o not in (faction.id, other)) >= limit
                       for f in (faction, partner)):
                    for f in (faction, partner):
                        self.problem(f.id, f"{PACTS[kind]['name']}未成立：有一方的{PACTS[kind]['name']}已達上限 {limit}")
                    continue
                until = self.day + min(offer["days"], back["days"])
                faction.pacts[other] = {"kind": kind, "until": until}
                partner.pacts[faction.id] = {"kind": kind, "until": until}
                self.event("pact", f"{faction.name}與{partner.name}締結{PACTS[kind]['name']}，至第 {until} 天", [faction.id, other],
                           faction=faction.id, by=other, act="sign", kind=kind, until=until)

    # ---------------------------------------------------------------- 調略
    def scheme(self, faction, city, act):
        plot, victim = PLOTS[act], self.factions[city.owner]
        chance = plot["chance"] + faction.bonus.get("plot", 0) - city.fx.get("guard", 0)
        chance -= 0.2 if any(a.stealth for a in self.armies_in(city.id, victim.id)) else 0
        chance += 0.15 if any(a.stealth for a in self.armies_in(city.id, faction.id)) else 0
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
        self.event("plot", f"{faction.name}對{victim.name}的{city.name}施展{plot['name']}，{'得手' if done else '失敗'}",
                   [faction.id, victim.id], city=city.id, faction=faction.id, by=victim.id, act=act, success=done)

    # ---------------------------------------------------------------- 歲入
    def domains(self):
        """一次掃過全國，回傳（{國家: [城池 id]}, {國家: 每日收入}, {國家: 今日農產}）；城內有敵軍時沒有收入。"""
        owned = {fid: [] for fid in self.factions}
        income, farm = dict.fromkeys(self.factions, 0), dict.fromkeys(self.factions, 0.0)
        season, climate = SEASONS[date(self.day)[1]]["farm"], self.climate
        crop = {region: season * HARVESTS[kind]["farm"] for region, kind in climate.harvest.items()}
        for city in self.cities.values():
            owner = city.owner
            if owner:
                owned[owner].append(city.id)
                if not self.strangers(city.id, owner):
                    income[owner] += city.income
                    farm[owner] += city.farm * crop[city.region]
        return owned, income, {fid: round(rice) for fid, rice in farm.items()}

    @staticmethod
    def tax_rate(faction):
        return REALM["tax"][faction.tax]["rate"] if faction else 1.0

    def income(self, fid):
        return self.domains()[1][fid]

    @staticmethod
    def upkeep(faction):
        """每日軍餉：全軍（含裝備）原價的固定比例。"""
        return round(faction.value * RULES["upkeep"] * (1 + faction.bonus.get("upkeep", 0)))

    def study(self, faction):
        """每日研究點。"""
        points = REALM["research"] + sum([c.research for c in self.cities.values() if c.owner == faction.id])
        return points * (1 + faction.bonus.get("research", 0))

    def learn(self, faction):
        """累積研究點，夠了就依序完成研究；前置技術會自動先研究。"""
        faction.knowledge += self.study(faction)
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
        _, income, farm = self.domains()
        unrest = {}
        for faction in self.alive():
            faction.traded = faction.plotted = 0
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
            self.learn(faction)
            unrest[faction.id] = -1.0 * bool(unpaid) - 1.5 * hungry
        self.locate()
        for city in self.cities.values():
            self.tend(city, unrest.get(city.owner, 0))

    def provision(self, faction, army, unpaid):
        """一支部隊過一天：吃飯、休息、欠餉逃兵、寒暑、駐地訓練。回傳國庫是否缺糧。"""
        army.stock(faction.bonus.get("food", 0))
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
        besieged = self.strangers(city.id, city.owner)
        if faction:
            change = rule["recover"] if city.loyalty < rule["goal"] else 0.0
            change += REALM["tax"][faction.tax]["loyalty"] + unrest - 0.5 * besieged
            change += city.fx.get("loyalty", 0) + city.kind.get("loyalty", 0) + faction.bonus.get("loyalty", 0)
            city.loyalty = min(100.0, max(0.0, city.loyalty + change))
            if city.loyalty < rule["revolt"] and self.rng.random() < rule["chance"]:
                self.revolt(city, faction)
                faction = self.factions.get(city.owner)
        bonus = faction.bonus if faction else {}
        city.recruit_left = city.recruit
        if not besieged:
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


