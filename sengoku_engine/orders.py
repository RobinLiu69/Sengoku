"""玩家指令：command() 回傳的每一種指令的檢查與執行。"""
from __future__ import annotations

from .catalog import ARMORS, FORMATIONS, GEARS, ROWS, RULES, UNITS, WEAPONS
from .model import (SLOTS, Leader, RuleError, Squad, afford, as_int, as_text, check_loadout, check_unlocked, form_army, levied, lookup,
                    parse_army, parse_queue, parse_squad, short, total_price, unit_price)
from .intel import DISPATCHED
from .realm import (BUILDINGS, GIVENS, LEADERS, PACES, PACTS, PLOTS, REALM, SHIPS, SIEGES, SURNAMES, TECHS, TRAITS)

MAX_ORDERS = 500


class Orders:
    """Match 的一部分：指令的入口是 apply_orders()，每種指令對應一個 order_ 開頭的方法。"""

    KINDS = ("move", "pace", "siege", "formation", "row", "guise", "recruit", "reinforce", "raise", "equip", "transfer", "merge",
             "appoint", "build", "demolish", "ship", "research", "tax", "trade", "plot", "spy", "feed", "decoy", "home", "pact", "break", "envoy")

    def apply_orders(self, faction, orders):
        if orders is None:
            return
        if not isinstance(orders, list):
            self.problem(faction.id, f"command() 必須回傳 list，收到 {short(orders)}")
            return
        if len(orders) > MAX_ORDERS:
            self.problem(faction.id, f"每天最多 {MAX_ORDERS} 個指令，多出的已忽略")
        for order in orders[:MAX_ORDERS]:
            kind = order.get("type") if isinstance(order, dict) else None
            known = isinstance(kind, str) and kind in self.KINDS
            try:
                if not isinstance(order, dict):
                    raise RuleError("指令必須是 dict")
                if not known:
                    raise RuleError(f"指令類型 {short(kind)} 不存在，可用：{', '.join(self.KINDS)}")
                if kind not in DISPATCHED or not self.dispatch(faction, order):
                    getattr(self, "order_" + kind)(faction, order)
                if kind == "move":
                    self.overheard(faction, order)
            except RuleError as err:
                if known and self.outdated(faction, order):
                    about = next((order[k] for k in ("army", "squad", "city") if isinstance(order.get(k), str)), None)
                    self.event("undelivered", f"指令 {kind} 沒有執行：{err}", [faction.id], faction=faction.id, order=kind, target=about, private=True)
                else:
                    self.problem(faction.id, f"指令 {kind if known else short(kind)} 被拒絕：{err}", short(order))
        self.sweep(faction)

    # ---------------------------------------------------------------- 部隊行動
    def order_move(self, faction, order):
        army = faction.army(order.get("army"))
        target = lookup(self.cities, order.get("to"), "目的地 to")
        route = order.get("route") or "any"
        if route not in ("any", "land"):
            raise RuleError("route 必須是 any 或 land")
        if army.retreating:
            raise RuleError("部隊正在敗退，抵達前無法指揮")
        distance = self.paths[route][0]
        if army.city:
            if target not in distance[army.city]:
                raise RuleError(f"沒有通往 {target} 的陸路")
            army.destination, army.route = None if target == army.city else target, route
            return
        road = army.road
        ahead = road["length"] - road["done"] + distance[road["to"]].get(target, float("inf"))
        back = road["done"] + distance[road["from"]].get(target, float("inf"))
        if min(ahead, back) == float("inf"):
            raise RuleError(f"沒有通往 {target} 的陸路")
        if back < ahead:
            army.road = self.reverse(road)
        army.destination, army.route = target, route

    @staticmethod
    def reverse(road):
        return dict(road, **{"from": road["to"], "to": road["from"], "done": road["length"] - road["done"]})

    def order_pace(self, faction, order):
        army = faction.army(order.get("army"))
        pace = lookup(PACES, order.get("pace"), "行軍方式 pace")
        if army.retreating:
            raise RuleError("部隊正在敗退，抵達前無法指揮")
        army.pace = pace

    def order_siege(self, faction, order):
        army = faction.army(order.get("army"))
        mode = lookup(SIEGES, order.get("mode"), "攻城方式 mode")
        for tech in SIEGES[mode].get("needs", ()):
            if tech not in faction.techs:
                raise RuleError(f"{SIEGES[mode]['name']}需要研究「{TECHS[tech]['name']}」({tech})")
        army.siege_mode = mode

    def order_formation(self, faction, order):
        army = faction.army(order.get("army"))
        formation = lookup(FORMATIONS, order.get("formation"), "陣形 formation")
        check_unlocked(faction, None, formation=formation)
        army.formation = formation

    def order_row(self, faction, order):
        _, squad = faction.squad(order.get("squad"))
        squad.row = lookup(ROWS, order.get("row"), "位置 row")

    # ---------------------------------------------------------------- 徵兵與裝備
    def supply_city(self, faction, cid):
        """可徵募、補員、換裝的城池：我方城池且沒有被他國部隊控制（訂有盟約的除外）。"""
        if cid is None:
            raise RuleError("部隊必須停在我方城池內")
        city = self.cities[cid]
        if city.owner != faction.id:
            raise RuleError("所在城池不屬於我方")
        if self.besieged(cid, faction.id):
            raise RuleError("城內有他國部隊，無法進行")
        return city

    def purchase(self, faction, city, specs):
        """付款徵兵；超出資金或徵兵上限時自動減員，一個都買不到才算失敗。"""
        for spec in specs:
            check_unlocked(faction, city, **{slot: spec[slot] for slot in SLOTS})
        bought, notes = afford(faction, city, specs, city.recruit_left)
        if not bought:
            raise RuleError("；".join(notes) or "沒有可徵募的小隊")
        city.recruit_left -= sum(levied(s["unit"], s["soldiers"]) for s in bought)
        return bought

    def order_recruit(self, faction, order):
        army = faction.army(order.get("army"))
        city = self.supply_city(faction, army.city)
        spec = parse_squad(order.get("squad"))
        key = (spec["unit"], spec["weapon"], spec["armor"], spec["gear"], spec["row"])
        if len(army.squads) >= RULES["max_squads"] and all(s.loadout != key for s in army.squads):
            raise RuleError(f"部隊已有 {RULES['max_squads']} 支小隊")
        for item in self.purchase(faction, city, [spec]):
            army.dilute(item["soldiers"])
            army.add(item, faction.training(city), faction.pride)

    def order_reinforce(self, faction, order):
        army, squad = faction.squad(order.get("squad"))
        city = self.supply_city(faction, army.city)
        check_unlocked(faction, city, **{slot: getattr(squad, slot) for slot in SLOTS})
        amount = as_int(order.get("soldiers"), "人數 soldiers")
        if amount < 1:
            raise RuleError("補員人數必須大於 0")
        amount = min(amount, int(city.recruit_left / UNITS[squad.unit]["effects"].get("levy", 1)))
        if amount < 1:
            raise RuleError("該城今日徵兵上限已用完")
        # 小額補員不受最少人數限制
        price = unit_price(squad.unit, squad.weapon, squad.armor, squad.gear, faction, city)
        amount = min(amount, int(faction.gold / price + 1e-9))
        if amount < 1:
            raise RuleError("資金不足")
        self.pay(faction, total_price(price, amount))
        faction.stats["raised"] += amount
        city.recruit_left -= levied(squad.unit, amount)
        army.dilute(amount)
        squad.absorb(amount, squad.max_morale, faction.training(city))

    def order_raise(self, faction, order):
        city = self.supply_city(faction, lookup(self.cities, order.get("city", faction.home), "城池 city"))
        faction.check_room()
        name, formation, specs, leader, notes = parse_army(order, faction, city)
        if notes:
            raise RuleError("；".join(notes))
        bought = self.purchase(faction, city, specs)
        army = form_army(faction, city, name, formation, bought)
        self.garrison.setdefault(city.id, {}).setdefault(faction.id, []).append(army)
        if leader:
            self.appoint(faction, army, leader)

    def order_equip(self, faction, order):
        army, squad = faction.squad(order.get("squad"))
        city = self.supply_city(faction, army.city)
        new = {"weapon": order.get("weapon", squad.weapon), "armor": order.get("armor", squad.armor),
               "gear": order.get("gear", squad.gear)}
        tables, price, changed = {"weapon": WEAPONS, "armor": ARMORS, "gear": GEARS}, 0.0, {}
        for slot, item in new.items():
            lookup(tables[slot], item, slot)
            old = getattr(squad, slot)
            if item != old:
                changed[slot] = item
                price += tables[slot][item]["cost"] - tables[slot][old]["cost"] * RULES["equip_refund"]
        check_loadout(squad.unit, **new)
        check_unlocked(faction, city, **changed)
        gap = (unit_price(squad.unit, new["weapon"], new["armor"], new["gear"], faction, city)
               - unit_price(squad.unit, squad.weapon, squad.armor, squad.gear, faction, city))     # 免得先徵有折扣的裝備再換掉
        cost = total_price(max(0.0, price, gap if changed else 0.0), squad.soldiers)
        if cost > faction.gold:
            raise RuleError("資金不足以換裝")
        self.pay(faction, cost)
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
        moving = Squad("", squad.unit, squad.weapon, squad.armor, squad.gear, amount, squad.row, squad.training, squad.pride)
        moving.morale = squad.morale
        if fresh:
            target = faction.new_army(order.get("name"), source.formation, source.city)
            target.food = source.food
            self.garrison.setdefault(source.city, {}).setdefault(faction.id, []).append(target)
        before = target.soldiers
        target.take_in(moving)
        target.dilute(amount, source, before)
        target.food = min(target.food, source.food)
        squad.soldiers -= amount
        if not squad.soldiers:
            source.squads.remove(squad)

    def order_merge(self, faction, order):
        """整支部隊併入同城的另一支部隊；相同裝備的小隊自動合併，大將跟著過去（對方沒有大將時）。"""
        source, target = faction.army(order.get("army")), faction.army(order.get("to"))
        if source is target:
            raise RuleError("不能併入自己")
        if not source.squads or not target.squads:
            raise RuleError("部隊今天已併入別的部隊")
        if not source.city or source.city != target.city:
            raise RuleError("兩支部隊必須在同一座城")
        fresh = {s.loadout for s in source.squads} - {s.loadout for s in target.squads}
        if len(target.squads) + len(fresh) > RULES["max_squads"]:
            raise RuleError(f"合併後會超過 {RULES['max_squads']} 支小隊")
        target.dilute(source.soldiers, source)
        squads, source.squads = source.squads, []
        for squad in squads:
            target.take_in(squad)
        target.food = min(target.food, source.food)
        if not target.leader:
            target.leader, source.leader = source.leader, None

    def appoint(self, faction, army, kind):
        """任命大將；部隊已有大將時換人（原大將離去）。"""
        if not army.leader and len(faction.leaders) >= faction.leader_limit:
            raise RuleError(f"大將人數已達上限 {faction.leader_limit}")
        if faction.gold < REALM["leader_cost"]:
            raise RuleError("資金不足以任命大將")
        self.pay(faction, REALM["leader_cost"])
        used = {a.leader.name for f in self.factions.values() for a in f.armies if a.leader}
        name = next((n for n in (self.rng.choice(SURNAMES) + self.rng.choice(GIVENS) for _ in range(20)) if n not in used), "無名氏")
        army.leader = Leader(kind, name)

    def order_appoint(self, faction, order):
        army = faction.army(order.get("army"))
        self.supply_city(faction, army.city)
        self.appoint(faction, army, lookup(LEADERS, order.get("leader"), "大將 leader"))

    # ---------------------------------------------------------------- 內政
    @staticmethod
    def pay(faction, cost):
        faction.gold -= min(faction.gold, cost)
        faction.stats["spent"] += cost

    @staticmethod
    def build_cost(faction, city, building):
        return round(BUILDINGS[building]["cost"] * (1 + faction.bonus.get("build_cost", 0)) * TRAITS[city.trait].get("build", 1))

    def order_build(self, faction, order):
        city = self.supply_city(faction, lookup(self.cities, order.get("city"), "城池 city"))
        key = lookup(BUILDINGS, order.get("building"), "建築 building")
        data = BUILDINGS[key]
        if city.project:
            raise RuleError(f"{city.name}正在興建{BUILDINGS[city.project[0]]['name']}")
        if key in city.buildings:
            raise RuleError(f"{city.name}已有{data['name']}")
        if len(city.buildings) >= city.slots:
            raise RuleError(f"{city.name}的建築格已滿（{city.slots} 格），可用 demolish 拆除")
        if data.get("port") and not city.port:
            raise RuleError(f"{data['name']}只能蓋在港口城")
        for tech in data.get("needs", ()):
            if tech not in faction.techs:
                raise RuleError(f"興建{data['name']}需要研究「{TECHS[tech]['name']}」({tech})")
        cost = self.build_cost(faction, city, key)
        if cost > faction.gold:
            raise RuleError(f"資金不足以興建{data['name']}（需 {cost} 金）")
        self.pay(faction, cost)
        city.project = [key, data["days"]]

    def order_demolish(self, faction, order):
        city = self.supply_city(faction, lookup(self.cities, order.get("city"), "城池 city"))
        key = lookup(BUILDINGS, order.get("building"), "建築 building")
        if key not in city.buildings:
            raise RuleError(f"{city.name}沒有{BUILDINGS[key]['name']}")
        city.buildings.remove(key)
        city.rebuild(faction.bonus)

    def order_ship(self, faction, order):
        city = self.supply_city(faction, lookup(self.cities, order.get("city"), "城池 city"))
        kind = lookup(SHIPS, order.get("ship"), "船種 ship")
        count = as_int(order.get("count", 1), "數量 count")
        if count < 1:
            raise RuleError("造船數量必須大於 0")
        if not city.port:
            raise RuleError(f"{city.name}不是港口城，不能造船")
        for tech in SHIPS[kind]["needs"]:
            if tech not in faction.techs:
                raise RuleError(f"建造{SHIPS[kind]['name']}需要研究「{TECHS[tech]['name']}」({tech})")
        change = 1 + faction.bonus.get("ship_cost", 0) + city.fx.get("ship_cost", 0)
        price = SHIPS[kind]["cost"] * max(0.4, change) * TRAITS[city.trait].get("build", 1)
        count = min(count, int(faction.gold / price + 1e-9))
        if count < 1:
            raise RuleError("資金不足以造船")
        self.pay(faction, total_price(price, count))
        faction.ships[kind] = faction.ships.get(kind, 0) + count

    def order_research(self, faction, order):
        queue, notes = parse_queue(order.get("tech"))
        if notes:
            raise RuleError("；".join(notes))
        faction.queue = [t for t in queue if t not in faction.techs]

    def order_tax(self, faction, order):
        faction.tax = lookup(REALM["tax"], order.get("rate"), "稅率 rate")

    def order_trade(self, faction, order):
        """買賣米：rice 為正是買進，為負是賣出；超過每日上限或負擔不起時自動減量。"""
        amount, rule = as_int(order.get("rice"), "數量 rice"), REALM["trade"]
        room = rule["daily"] - faction.traded
        if not amount or room <= 0:
            raise RuleError("買賣數量不能是 0" if not amount else f"今日買賣已達上限 {rule['daily']}")
        if amount > 0:
            amount = min(amount, room, int(faction.gold / rule["buy"]))
            if amount < 1:
                raise RuleError("資金不足以買米")
            faction.gold -= total_price(rule["buy"], amount)
            faction.rice += amount
        else:
            amount = min(-amount, room, int(faction.rice))
            if amount < 1:
                raise RuleError("沒有米可以賣")
            faction.rice -= amount
            faction.gold += int(amount * rule["sell"])
        faction.traded += amount

    # ---------------------------------------------------------------- 調略與外交
    def order_plot(self, faction, order):
        """調略：目標城須在視野內。當天立即判定；得手時對方只知道出了事，失手才會被查出是誰做的。"""
        act = lookup(PLOTS, order.get("act"), "調略 act")
        city, plot = self.cities[lookup(self.cities, order.get("city"), "城池 city")], PLOTS[act]
        if faction.plotted >= REALM["plots"]:
            raise RuleError(f"每天最多 {REALM['plots']} 次調略")
        if act == "persuade" and not any(self.cities[n].owner == faction.id for n in city.neighbors):
            raise RuleError("只能勸降與我方城池相鄰的城")
        if city.id not in self.vision(faction):         # 要先檢查，免得從其他錯誤訊息看出那座城是誰的
            raise RuleError("目標城不在視野內")
        if city.owner == faction.id or (city.owner is None and act != "persuade"):
            raise RuleError("只能對他國的城池調略")
        if act == "persuade" and self.occupied([a for other in self.factions if other not in (faction.id, city.owner) for a in self.armies_in(city.id, other)]):
            raise RuleError(f"{city.name}已被其他國家包圍")
        if self.friendly(faction.id, city.owner):
            raise RuleError("與對方訂有盟約，不能調略")
        if faction.gold < plot["cost"]:
            raise RuleError("資金不足以調略")
        self.pay(faction, plot["cost"])
        faction.plotted += 1
        self.scheme(faction, city, act, order)

    def rival(self, faction, fid):
        if not isinstance(fid, str) or fid not in self.factions or fid == faction.id:
            raise RuleError(f"國家 {short(fid)} 不存在")
        if not self.factions[fid].alive:
            raise RuleError(f"{self.name(fid)}已滅亡")
        return self.factions[fid]

    def order_pact(self, faction, order):
        """提議盟約；對方在有效天數內也提議同一種盟約就成立，天數取較短的一方。"""
        other = self.rival(faction, order.get("to"))
        kind = lookup(PACTS, order.get("kind"), "盟約 kind")
        low, high = REALM["pact_days"]
        days = min(high, max(low, as_int(order.get("days", 60), "天數 days")))
        arrive, sent = self.day + self.ride(faction, other.home), faction.offers.get(other.id)
        until = arrive + REALM["envoy_days"]
        if sent and sent["kind"] == kind:           # 重送同一種提議只是延長期限，先前派出的使者照樣算數
            arrive = min(arrive, sent["arrive"])
        faction.offers[other.id] = {"kind": kind, "days": days, "arrive": arrive, "until": until}

    def order_break(self, faction, order):
        """片面毀約：預告幾天後失效，並損失民忠。"""
        other = self.rival(faction, order.get("to"))
        pact = faction.pacts.get(other.id)
        if not pact:
            raise RuleError("與對方沒有盟約")
        end = self.day + REALM["break_notice"]
        if pact["until"] <= end:
            raise RuleError("盟約即將到期，不需要毀約")
        pact["until"] = other.pacts[faction.id]["until"] = end
        for city in self.owned(faction.id):
            city.loyalty = max(0.0, city.loyalty - REALM["break_loyalty"])
        faction.esteem(REALM["prestige"]["break"])
        self.event("pact", f"{faction.name}背棄與{other.name}的{PACTS[pact['kind']]['name']}", [faction.id, other.id],
                   faction=faction.id, by=other.id, act="break", kind=pact["kind"], until=end)

    def order_envoy(self, faction, order):
        """遣使：致贈金錢、米，或傳一句話給對方；使者走到對方居城才送達。每天對每個國家只能一次。"""
        other = self.rival(faction, order.get("to"))
        if other.id in faction.visited:
            raise RuleError(f"今天已經遣使到{other.name}")
        gold = as_int(order.get("gold", 0), "金額 gold")
        rice = as_int(order.get("rice", 0), "數量 rice")
        text = as_text(order.get("text"), "", 60)
        if gold < 0 or rice < 0 or not (gold or rice or text):
            raise RuleError("envoy 需要 gold、rice（不可為負）或 text")
        faction.visited.add(other.id)
        gold, rice = min(gold, faction.gold), min(rice, int(faction.rice))
        faction.gold, faction.rice = faction.gold - gold, faction.rice - rice
        if gold or rice:
            self.gifts.append((self.day + self.ride(faction, other.home), faction.id, other.id, gold, rice))
        gift = "、".join([f"{gold} 金"] * bool(gold) + [f"{rice} 米"] * bool(rice))
        self.event("envoy", f"{faction.name}遣使{other.name}" + (f"，致贈 {gift}" if gift else "") + (f"：「{text}」" if text else ""),
                   [faction.id, other.id], faction=faction.id, by=other.id, gold=gold, rice=rice, text_said=text, private=True)
