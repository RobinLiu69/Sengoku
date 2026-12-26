"""資料模型：小隊、部隊、大將、城池、勢力，以及道具組合的驗證、取得條件與費用計算。"""
from __future__ import annotations

import functools
import itertools
import math

from .catalog import (ARMORS, EFFECTS, FORMATIONS, GEARS, MELEE_CLASSES, ROWS, RULES, TERRAIN, UNITS, WEAPON_CLASSES,
                      WEAPONS)
from .realm import BUILDINGS, CASTLES, DOCTRINES, GUISES, HIRED, LEADERS, PACES, REALM, SHIPS, TECHS, TRAITS

SLOTS = {"unit": UNITS, "weapon": WEAPONS, "armor": ARMORS, "gear": GEARS}
FULL_STAMINA = 100.0


class RuleError(Exception):
    """玩家的指令或編成違反規則；訊息會直接顯示給玩家。"""


# -------------------------------------------------------------------- 輸入處理
def as_int(value, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RuleError(f"{what} 必須是整數，收到 {short(value)}")
    if isinstance(value, float) and not math.isfinite(value):
        raise RuleError(f"{what} 必須是有限的整數")
    return int(value)


def as_text(value, default, limit=24):
    if not isinstance(value, str):
        return default
    text = "".join(ch for ch in value[:20 * limit] if ch.isprintable()).strip()
    return text[:limit] or default


def trim(value, level=3):
    """只留下開頭的內容；玩家可能傳來很大的資料，寫錯誤訊息時不必整份處理。"""
    if isinstance(value, str):
        return value[:60]
    if isinstance(value, (dict, list)) and not level:
        return "…"
    if isinstance(value, dict):
        return {key: trim(value[key], level - 1) for key in itertools.islice(value, 12)}
    return [trim(x, level - 1) for x in value[:12]] if isinstance(value, list) else value


def short(value):
    text = repr(trim(value))
    return text if len(text) <= 60 else text[:57] + "..."


def lookup(table, key, what):
    if not isinstance(key, str) or key not in table:
        raise RuleError(f"{what} {short(key)} 不存在，可用：{', '.join(table)}")
    return key


# -------------------------------------------------------------------- 裝備規則
def check_loadout(unit, weapon, armor, gear):
    """檢查兵種能否使用這組裝備，不合法時丟出 RuleError。"""
    u, w, a, g = UNITS[unit], WEAPONS[weapon], ARMORS[armor], GEARS[gear]
    if w["class"] not in u["weapons"]:
        names = "、".join(WEAPON_CLASSES[c] for c in u["weapons"])
        raise RuleError(f"{u['name']}({unit})不能使用 {w['name']}({weapon})，可用武器類別：{names}")
    for item, item_id in ((w, weapon), (g, gear)):
        if "only" in item and not set(item["only"]) & set(u["tags"]):
            raise RuleError(f"{u['name']}({unit})不能使用 {item['name']}({item_id})，限定：{item['only']}")
    if "classes" in g and w["class"] not in g["classes"]:
        raise RuleError(f"{g['name']}({gear})只能搭配武器類別 {g['classes']}，但武器是 {w['name']}({weapon})")
    if a["weight"] > u["max_weight"]:
        raise RuleError(f"{u['name']}({unit})的鎧甲重量上限是 {u['max_weight']}，"
                        f"{a['name']}({armor})重量為 {a['weight']}")


@functools.lru_cache(maxsize=None)
def conditions(need):
    """把 "trait:temple+tech:hayago" 拆成 (("trait", "temple"), ("tech", "hayago"))。"""
    return tuple(tuple(part.partition(":")[::2]) for part in need.split("+"))


def explain(needs):
    """取得條件的中文說明。"""
    def one(kind, key):
        table = {"tech": (TECHS, "研究"), "trait": (TRAITS, "特產"), "castle": (CASTLES, "城格"), "doctrine": (DOCTRINES, "家風")}
        if kind == "port":
            return "港口城"
        if kind == "region":
            from .worldmap import REGIONS
            return f"{REGIONS[key]}的城"
        return f"{table[kind][1]}「{table[kind][0][key]['name']}」"
    return "，或".join("＋".join(one(*c) for c in conditions(need)) for need in needs)


def met(needs, faction, city):
    """國家在這座城是否符合取得條件；needs 為空代表人人可用。"""
    def one(kind, key):
        if kind == "tech":
            return key in faction.techs
        if kind == "doctrine":
            return key == faction.doctrine
        if city is None:
            return False
        if kind == "port":
            return city.port
        return getattr(city, kind) == key
    return not needs or any(all(one(*c) for c in conditions(need)) for need in needs)


def check_unlocked(faction, city, **items):
    """items：unit、weapon、armor、gear、formation 的 id；還不能取得時丟出 RuleError。"""
    for slot, key in items.items():
        item = (FORMATIONS if slot == "formation" else SLOTS[slot])[key]
        if item["needs"] and not met(item["needs"], faction, city):
            raise RuleError(f"還不能使用 {item['name']}({key})，需要：{explain(item['needs'])}")


def unit_price(unit, weapon, armor, gear, faction=None, city=None):
    """每名士兵的費用（含裝備）。給了國家與城池時，計入家風、特產與建築的折扣。"""
    u, w = UNITS[unit], WEAPONS[weapon]
    price = u["cost"] + w["cost"] + ARMORS[armor]["cost"] + GEARS[gear]["cost"]
    change = 0.0
    horse, gun = u["kind"] == "horse", w["class"] in ("gun", "cannon")
    if faction:
        bonus = faction.bonus
        change += bonus.get("horse_cost", 0) * horse + bonus.get("gun_cost", 0) * gun
    if city:
        fx = city.fx
        change += fx.get("horse_cost", 0) * horse + fx.get("gun_cost", 0) * gun + fx.get("kit_cost", 0)
        discount = TRAITS[city.trait].get("discount")
        if discount and {"kind": u["kind"], "class": w["class"], "unit": unit}[discount[0]] in discount[1]:
            price *= discount[2]
    return price * max(0.4, 1 + change)


def total_price(price, soldiers):
    return int(math.ceil(price * soldiers - 1e-9))


class Kit:
    """一套裝備（兵種＋武器＋鎧甲＋配件）彙整後的數值，由所有相同裝備的小隊共用。"""

    def __init__(self, unit, weapon, armor, gear):
        self.fx = fx = {}
        for table, key in ((UNITS, unit), (WEAPONS, weapon), (ARMORS, armor), (GEARS, gear)):
            for name, value in table[key]["effects"].items():
                kind = EFFECTS[name][0]
                if name not in fx:
                    fx[name] = value
                elif kind == "mul":
                    fx[name] *= value
                elif kind == "add":
                    fx[name] += value
                elif kind == "army_min":
                    fx[name] = min(fx[name], value)
                elif kind == "army_max":
                    fx[name] = max(fx[name], value)
        self.u, self.w = UNITS[unit], WEAPONS[weapon]
        self.a, self.g = ARMORS[armor], GEARS[gear]
        self.kind = self.u["kind"]
        self.style = self.a["style"]
        self.weapon_class = self.w["class"]
        self.melee = self.weapon_class in MELEE_CLASSES
        self.mounted = "mounted" in self.u["tags"]
        self.infiltrator = "infiltrator" in self.u["tags"]
        self.agile = self.mounted or self.infiltrator               # 可以迂迴，也能在第 1 回合就接敵
        self.skirmisher = bool(fx.get("skirmisher"))
        self.attack = (self.u["melee"] if self.melee else self.u["ranged"]) + self.w["attack"]
        self.weight = self.a["weight"] + self.w["weight"] + self.g["weight"]
        self.speed = max(1, self.u["speed"] - self.weight // 2)
        self.max_morale = self.u["morale"] + fx.get("morale", 0)
        self.reload = self.w["reload"]
        self.tiring = fx.get("tiring", 1.0) * (1 + 0.12 * max(0, self.weight - (2 if self.mounted else 1)))
        self.price = unit_price(unit, weapon, armor, gear)
        defense = (self.defense(False) + self.defense(True)) / 2
        self.quality = math.sqrt(self.attack * fx.get("dealt", 1.0) / self.reload * defense) / 10   # 士氣全滿時的每人戰力
        self.siege = self.u["siege"] * 0.1 * fx.get("siege_mult", 1.0)
        self.cannon = self.w["siege"] * 0.1 * fx.get("siege_mult", 1.0)                             # 武器的攻城力，砲類受城格影響
        self.braced = self.weapon_class == "polearm" or bool(fx.get("barricade"))

    def defense(self, ranged, pierce=0.0):
        armor = self.a["ranged_def"] if ranged else self.a["melee_def"]
        return self.u["defense"] + armor * (1.0 - pierce)


kit_for = functools.lru_cache(maxsize=None)(Kit)


class Squad:
    """一支小隊：同一兵種、同一套裝備。"""

    def __init__(self, sid, unit, weapon, armor, gear, soldiers, row, training=None, pride=0):
        self.id = sid
        self.unit = unit
        self.weapon = weapon
        self.armor = armor
        self.gear = gear
        self.soldiers = soldiers
        self.row = row
        self.training = float(RULES["training"]["start"] if training is None else training)     # 練度 0~100
        self.pride = pride          # 國家加成的士氣上限
        self.shown = (None, None, None)     # 上次算好的 view() 與 brief()，見 faces()
        self.refresh()
        self.morale = float(self.max_morale)

    def refresh(self):
        """裝備改變時換上新的彙整數值；常用的直接放在小隊上，省去多一層查找。"""
        kit = self.kit = kit_for(self.unit, self.weapon, self.armor, self.gear)
        self.fx, self.w = kit.fx, kit.w
        self.speed, self.price = kit.speed, kit.price
        self.max_morale = kit.max_morale + self.pride

    @property
    def loadout(self):
        return self.unit, self.weapon, self.armor, self.gear, self.row

    def absorb(self, soldiers, morale, training):
        """併入同裝備的士兵，士氣與練度取人數加權平均。"""
        total = self.soldiers + soldiers
        self.morale = (self.morale * self.soldiers + morale * soldiers) / total
        self.training = (self.training * self.soldiers + training * soldiers) / total
        self.soldiers = total

    def lose(self, rate):
        """損失一定比例的士兵（至少 1 人），回傳人數。"""
        gone = min(self.soldiers, max(1, round(self.soldiers * rate))) if rate > 0 else 0
        self.soldiers -= gone
        return gone

    def flag(self, name):
        return bool(self.fx.get(name))

    @property
    def power(self):
        """戰力估計值：只看兵力、攻防、練度與士氣，不含相剋、地形與天候。"""
        return (self.soldiers * self.kit.quality * (0.5 + 0.5 * self.morale / self.max_morale)
                * (1 + RULES["training"]["effect"] * self.training))

    @property
    def value(self):
        return self.soldiers * self.price

    def faces(self):
        """（目前的狀況, view(), brief()）；狀況沒有改變就沿用上次的結果，多數小隊每天都一樣。"""
        now = self.soldiers, self.morale, self.training, self.max_morale, self.row, self.kit, self.id
        if self.shown[0] != now:
            kit, morale, training = self.kit, self.morale, self.training
            self.shown = now, {
                "id": self.id, "unit": self.unit, "weapon": self.weapon, "armor": self.armor, "gear": self.gear,
                "soldiers": self.soldiers, "row": self.row,
                "morale": round(morale, 1), "max_morale": self.max_morale, "training": round(training, 1),
                "kind": kit.kind, "mounted": kit.mounted, "ranged": not kit.melee, "weapon_class": kit.weapon_class,
                "price": self.price, "power": round(self.power, 1),
            }, [self.unit, self.weapon, self.armor, self.gear, self.row, self.soldiers, round(morale), self.max_morale, round(training)]
        return self.shown

    def view(self):
        """給玩家看的資料。同一份會重複使用，要修改請先複製。"""
        return self.faces()[1]

    def brief(self):
        """寫進回放的資料。同一份會重複使用，不可修改。"""
        return self.faces()[2]


class Leader:
    """大將：一支部隊最多一位，效果隨等級提升。"""

    def __init__(self, kind, name):
        self.kind, self.name = kind, name
        self.data = LEADERS[kind]
        self.level, self.exp = 1, 0.0

    @property
    def scale(self):
        return 1 + REALM["leader_level"]["step"] * (self.level - 1)

    def battle(self, effect):
        """會戰效果的倍率；等級越高，離 1 越遠。"""
        value = self.data["battle"].get(effect)
        return 1.0 if value is None else 1 + (value - 1) * self.scale

    def trait(self, name):
        return self.data.get(name, 0) * self.scale

    @property
    def valor(self):
        """武藝：一騎討時比高下。"""
        return self.data["valor"] + self.level - 1

    def learn(self, exp):
        """累積經驗，回傳是否升級。"""
        rule, before = REALM["leader_level"], self.level
        self.exp += exp
        while self.level < rule["max"] and self.exp >= rule["exp"] * self.level:
            self.exp -= rule["exp"] * self.level
            self.level += 1
        return self.level > before

    def view(self):
        return {"kind": self.kind, "name": self.name, "level": self.level, "exp": round(self.exp, 1), "valor": self.valor}


class Army:
    def __init__(self, aid, side, name, formation, city):
        self.id = aid
        self.side = side            # 所屬國家 id
        self.name = name
        self.formation = formation
        self.city = city            # 所在城池；在道路上時為 None
        self.road = None            # {"from", "to", "done", "length", "kind"}
        self.destination = None
        self.route = "any"          # any / land：只走陸路
        self.pace = "normal"
        self.guise = "true"
        self.siege_mode = "siege"
        self.leader = None
        self.ships = {}             # 出海時配給的船 {船種: 艘數}
        self.hired = 0              # 出海時搭雇船的人數
        self.retreating = False
        self.moved = False
        self.works = 0.0            # 築陣完成的比例；移動後歸零
        self.inside = 0.0           # 翻臉時已在城牆之內的人所占的比例；離開那座城後歸零
        self.squads = []
        self.next_squad = 1
        self.food = RULES["base_food"]
        self.max_food = RULES["base_food"]
        self.record = {"battles": 0, "wins": 0, "kills": 0, "lost": 0}

    def add(self, spec, training=None, pride=0):
        """加入新兵；部隊裡已有相同裝備與位置的小隊時直接合併。"""
        key = (spec["unit"], spec["weapon"], spec["armor"], spec["gear"], spec["row"])
        training = RULES["training"]["start"] if training is None else training
        for squad in self.squads:
            if squad.loadout == key:
                squad.absorb(spec["soldiers"], squad.max_morale, training)
                return squad
        if len(self.squads) >= RULES["max_squads"]:
            raise RuleError(f"{self.id} 已有 {RULES['max_squads']} 支小隊")
        squad = Squad(f"{self.id}-{self.next_squad}", *key[:4], spec["soldiers"], spec["row"], training, pride)
        self.next_squad += 1
        self.squads.append(squad)
        return squad

    def take_in(self, squad):
        """接收從其他部隊改編過來的小隊。"""
        for own in self.squads:
            if own.loadout == squad.loadout:
                own.absorb(squad.soldiers, squad.morale, squad.training)
                return
        if len(self.squads) >= RULES["max_squads"]:
            raise RuleError(f"{self.id} 已有 {RULES['max_squads']} 支小隊")
        squad.id = f"{self.id}-{self.next_squad}"
        self.next_squad += 1
        self.squads.append(squad)

    def dilute(self, soldiers, source=None, before=None):
        """新來的人（soldiers 名，來自 source 部隊或新兵）加入：築陣的完成度、在城內的比例都依人數平均。before：加入前的人數。"""
        before = self.soldiers if before is None else before
        if before + soldiers:
            works, inside = (source.works, source.inside) if source else (0.0, 0.0)
            self.works = (self.works * before + works * soldiers) / (before + soldiers)
            self.inside = (self.inside * before + inside * soldiers) / (before + soldiers)

    @property
    def soldiers(self):
        return sum([s.soldiers for s in self.squads])

    @property
    def diggers(self):
        """築陣、築堤時的人力：黑鍬眾與農兵一人抵數人。"""
        return sum([s.soldiers * s.fx.get("digger", 1) for s in self.squads])

    @property
    def at_sea(self):
        return bool(self.road) and self.road["kind"] == "sea"

    @property
    def speed(self):
        """陸上行軍速度（每天的路程）；海上改用船速，見 sail_speed()。"""
        if not self.squads:
            return 1
        slowest = min([s.speed for s in self.squads]) + FORMATIONS[self.formation]["effects"].get("march", 0)
        if self.leader and self.leader.data.get("ride") and all([s.kit.mounted for s in self.squads]):
            slowest += self.leader.data["ride"]
        return max(1, slowest) * PACES[self.pace].get("speed", 1) * GUISES[self.guise]["speed"]

    def sail_speed(self, bonus=0):
        slowest = min([SHIPS[s]["speed"] for s in self.ships] + ([HIRED["speed"]] if self.hired else []), default=0)
        slowest += self.leader.data.get("sail", 0) if self.leader else 0
        return max(1, REALM["sea_speed"] + slowest + bonus) * PACES[self.pace].get("speed", 1)

    @property
    def power(self):
        return sum([s.power for s in self.squads])

    def siege(self, cannon=1.0):
        """每日攻城力。cannon：砲對這種城格的倍率。"""
        total = 0.0
        for s in self.squads:
            kit = s.kit
            total += s.soldiers * (kit.siege + kit.cannon * (cannon if kit.weapon_class == "cannon" else 1.0))
        return total * (1 + (self.leader.trait("siege") if self.leader else 0))

    @property
    def value(self):
        return sum([s.value for s in self.squads])

    def stock(self, bonus):
        """重新計算兵糧上限；bonus 是國家加成的天數。"""
        self.max_food = RULES["base_food"] + int(self.aura("army_food", 0) + bonus + 1e-9)
        return self.max_food

    @property
    def stealth(self):
        for squad in self.squads:
            if not squad.fx.get("stealth"):
                return False
        return bool(self.squads)

    @property
    def scouts(self):
        """有足夠的早馬或忍者外出偵察時為 1。"""
        return int(self.lookouts >= REALM["intel"]["scouts"])

    @property
    def lookouts(self):
        """擔任斥候的人數。"""
        return sum([s.soldiers for s in self.squads if "army_scout" in s.fx])

    def aura(self, effect, neutral):
        """「全部隊」效果：不疊加，且攜帶者達到一定比例才有全額，避免只帶幾個人就讓大軍受惠。"""
        carriers = [(abs(s.fx[effect] - neutral), s.soldiers) for s in self.squads if effect in s.fx]
        if not carriers:
            return float(neutral)
        carriers.sort(reverse=True)
        total, count, best = max(1, self.soldiers), 0, 0.0
        for gain, soldiers in carriers:
            count += soldiers
            best = max(best, gain * min(1.0, count / total / RULES["aura_share"]))
        return neutral - best if EFFECTS[effect][0] == "army_min" else neutral + best

    def view(self):
        road = self.road
        return {
            "id": self.id, "name": self.name, "city": self.city,
            "road": dict(road, done=round(road["done"], 2)) if road else None,
            "destination": self.destination, "route": self.route, "retreating": self.retreating,
            "formation": self.formation, "pace": self.pace, "guise": self.guise, "siege_mode": self.siege_mode, "works": round(self.works, 2),
            "inside": round(self.inside, 2),
            "leader": self.leader.view() if self.leader else None,
            "at_sea": self.at_sea, "ships": dict(self.ships), "hired": self.hired,
            "speed": self.speed, "soldiers": self.soldiers,
            "power": round(self.power, 1), "siege": round(self.siege(), 1),
            "food": self.food, "max_food": self.max_food,
            "squads": [s.view() for s in self.squads],
        }


class City:
    def __init__(self, cid, data):
        self.id = cid
        self.name = data["name"]
        self.region = data["region"]
        self.x, self.y = data["x"], data["y"]
        self.terrain, self.castle, self.trait = data["terrain"], data["castle"], data["trait"]
        castle, trait = CASTLES[self.castle], TRAITS[self.trait]
        self.kind = castle
        rule = REALM["farm"]
        self.base_income = data["income"] * castle["income"] * trait.get("income", 1)
        self.base_farm = ((rule["base"] + rule["recruit"] * data["recruit"]) * TERRAIN[self.terrain]["farm"]
                          * castle["farm"] * trait.get("farm", 1))
        self.base_defense = data["defense"] * castle["defense"]
        self.base_recruit = data["recruit"]
        self.slots = castle["slots"]
        self.port = False           # 有海路相連
        self.dam = 0.0              # 水攻的堤防進度，1 為淹水
        self.owner = None           # 國家 id；None 為中立
        self.neighbors, self.roads = {}, {}
        self.buildings = []
        self.project = None         # 興建中：[建築, 剩餘天數]
        self.loyalty = float(REALM["loyalty"]["neutral"])
        self.stores = 0.0           # 被包圍時的存糧（天）
        self.rebuild()
        self.defense = float(self.max_defense)
        self.recruit_left = self.recruit
        self.stores = self.max_stores
        self.income, self.farm = round(self.base_income), round(self.base_farm)

    def rebuild(self, bonus=None):
        """建築、城主或城主的加成改變後，重新計算由它們決定的數值。"""
        bonus = bonus or {}
        self.fx = fx = {}
        for key in self.buildings:
            for name, value in BUILDINGS[key]["effects"].items():
                fx[name] = fx.get(name, 0) + value
        self.max_defense = round(self.base_defense * (1 + fx.get("defense", 0) + bonus.get("defense", 0)))
        self.recruit = round(self.base_recruit * (1 + fx.get("recruit", 0) + bonus.get("recruit", 0)))
        self.max_stores = float(self.kind["stores"] + fx.get("stores", 0) + bonus.get("stores", 0))
        self.wall = self.kind["wall"] + fx.get("wall", 0)
        self.research = fx.get("research", 0) + self.kind.get("research", 0) + TRAITS[self.trait].get("research", 0)     # 每日研究點
        self.stores = min(self.stores, self.max_stores)
        if hasattr(self, "defense"):
            self.defense = min(self.defense, float(self.max_defense))

    def economy(self, bonus, tax):
        """依民忠、建築與國家加成更新每日收入，以及不計季節與收成的農產。"""
        floor = REALM["loyalty"]["floor"]
        rate = tax * (floor + (1 - floor) * self.loyalty / 100)
        fx = self.fx
        extra = fx.get("income", 0) + bonus.get("income", 0)
        if self.port:
            extra += bonus.get("port_income", 0)
        if self.trait == "mine":
            extra += bonus.get("mine_income", 0)
        self.income = round(self.base_income * (1 + extra) * rate)
        self.farm = round(self.base_farm * (1 + fx.get("farm", 0) + bonus.get("farm", 0)) * rate)

    @property
    def rest(self):
        """我軍駐留時每日恢復的士氣。"""
        return TRAITS[self.trait].get("rest", RULES["rest_home"]) + self.fx.get("rest", 0)

    def make_home(self, owner):
        """成為某國居城：收入、農產、城防與徵兵上限提高到至少居城水準，之後易主也不會改變。"""
        home = RULES["home"]
        self.base_income = max(self.base_income, home["income"])
        self.base_farm = max(self.base_farm, home["farm"])
        self.base_defense = max(self.base_defense, home["defense"])
        self.base_recruit = max(self.base_recruit, home["recruit"])
        self.slots = max(self.slots, home["slots"])
        self.owner = owner
        self.loyalty = float(REALM["loyalty"]["home"])
        self.rebuild()
        self.defense, self.recruit_left = float(self.max_defense), self.recruit

    def fixed(self):
        """整場不變的公開資料。"""
        return {"id": self.id, "name": self.name, "region": self.region, "x": self.x, "y": self.y, "terrain": self.terrain,
                "castle": self.castle, "trait": self.trait, "port": self.port, "slots": self.slots,
                "neighbors": self.neighbors, "roads": self.roads}

    def live(self):
        """每天會變動的資料，順序同 LIVE。"""
        project = self.project
        return (self.owner, round(float(self.defense), 1), self.max_defense, round(self.dam, 2), self.recruit_left, self.recruit,
                round(self.loyalty), self.income, self.farm, round(float(self.stores), 1), self.buildings[:], project and project[:])


LIVE = ("owner", "defense", "max_defense", "dam", "recruit_left", "recruit", "loyalty", "income", "farm", "stores", "buildings", "project")
OUTSIDE = 4         # LIVE 的前幾項從城外就看得到，其餘是城內的情況


class Faction:
    def __init__(self, fid, name, author, home):
        self.id = fid
        self.name = name
        self.author = author
        self.home = self.origin = home      # 目前與開局時的居城
        self.moved_home = -999
        self.moving = None          # 遷居途中：{"to", "arrive"}
        self.book = None            # 所知的全國城池，見 sight.py；下面幾項是帳本的附屬資料
        self.count = {}             # 依帳本計算的各國城數
        self.lit = set()            # 昨天有新消息的城
        self.fresh = set()          # 還沒告訴玩家程式的變動
        self.serial = 0             # 第幾次把帳本交給玩家程式
        self.rides = None           # 帳本裡的使番天數是依哪一份算的
        self.dossiers = {}          # 所知的各國國情
        self.couriers = []          # 還在路上的軍令
        self.mail = []              # 還在路上的消息：（送達日, 事件）
        self.spies = {}             # 細作 {城: {"act", "arrive", "inside", "lie"}}
        self.ghosts = []            # 信以為真的虛報敵軍
        self.gold = RULES["start_gold"]
        self.rice = float(RULES["start_rice"])
        self.doctrine = None
        self.techs = []             # 已研究的技術，依取得順序
        self.queue = []             # 接下來要研究的技術
        self.knowledge = 0.0        # 尚未使用的研究點
        self.tax = "normal"
        self.prestige = float(REALM["prestige"]["start"])       # 威信 0~100
        self.ships = {}             # 停在港內、可調度的船
        self.bonus = {}
        self.pride = self.uplift = 0    # 全軍士氣上限的加成；其中來自威信的部分
        self.pacts = {}             # {國家: {"kind", "until"}}
        self.offers = {}            # 我方提議中的盟約 {國家: {"kind", "days", "until"}}
        self.armies = []
        self.army_limit = RULES["command"]["base"] + RULES["command"]["city"]      # 每天依城數更新
        self.next_army = 1
        self.alive = True
        self.fallen_day = None
        self.fallen_by = None
        self.rank = None
        self.traded = 0             # 今天已買賣的米
        self.plotted = 0            # 今天已進行的調略次數
        self.visited = set()        # 今天已經遣使的國家
        self.errors = []            # 上一天被拒絕的指令，會回報給玩家
        self.events = []            # 上一天看得到的事件
        self.stats = dict.fromkeys(("raised", "lost", "killed", "spent", "wins", "losses", "draws", "starved", "frozen", "stormed",
                                    "deserted", "taken", "fallen", "revolts", "built", "looted", "plots", "drowned",
                                    "sea_battles", "ambushes", "hunted", "nights", "duels", "persuaded", "tolls",
                                    "spies", "caught", "fooled", "intercepts"), 0)

    @property
    def soldiers(self):
        return sum([a.soldiers for a in self.armies])

    @property
    def value(self):
        """全軍（含裝備）的原價。"""
        return sum([a.value for a in self.armies])

    def adopt(self, doctrine):
        data = DOCTRINES[doctrine]
        self.doctrine = doctrine
        self.techs += [t for t in data.get("techs", ()) if t not in self.techs]
        self.ships = dict(data.get("ships", {}))
        self.prestige += data["effects"].get("prestige", 0)
        self.recount()

    def esteem(self, change):
        """威信增減。"""
        self.prestige = min(100.0, max(0.0, self.prestige + change))

    @property
    def standing(self):
        """威信與 50 的差距。"""
        return self.prestige - 50

    def recount(self):
        """重新加總家風與技術的加成，並更新所有小隊的士氣上限。"""
        self.bonus = bonus = {}
        for source in ([DOCTRINES[self.doctrine]] if self.doctrine else []) + [TECHS[t] for t in self.techs]:
            for name, value in source["effects"].items():
                bonus[name] = bonus.get(name, 0) + value
        self.uplift = round(self.standing * REALM["prestige"]["morale"])
        self.pride = pride = bonus.get("morale", 0) + self.uplift
        for army in self.armies:
            for squad in army.squads:
                gain = pride - squad.pride
                squad.pride = pride
                squad.max_morale += gain
                squad.morale = max(1.0, squad.morale + gain)

    def training(self, city=None):
        """在這座城徵募的新兵練度。"""
        return min(100.0, RULES["training"]["start"] + self.bonus.get("training", 0) + (city.fx.get("training", 0) if city else 0))

    @property
    def leader_limit(self):
        return REALM["max_leaders"] + self.bonus.get("leaders", 0)

    @property
    def leaders(self):
        return [a.leader for a in self.armies if a.leader]

    def army(self, aid):
        for army in self.armies:
            if army.id == aid:
                return army
        raise RuleError(f"找不到我方部隊 {short(aid)}")

    def squad(self, sid):
        for army in self.armies:
            for squad in army.squads:
                if squad.id == sid:
                    return army, squad
        raise RuleError(f"找不到我方小隊 {short(sid)}")

    def check_room(self):
        if len(self.armies) >= self.army_limit:
            raise RuleError(f"部隊數已達上限 {self.army_limit}，請先用 merge 合併")

    def new_army(self, name, formation, city):
        self.check_room()
        army = Army(f"{self.id}-{self.next_army}", self.id, as_text(name, f"第{self.next_army}隊", 12), formation, city)
        self.next_army += 1
        self.armies.append(army)
        return army


# -------------------------------------------------------------------- 編成解析
def parse_squad(data):
    """把玩家的小隊設定轉成合法規格；armor、gear、row 可省略。"""
    if not isinstance(data, dict):
        raise RuleError(f"小隊必須是 dict，收到 {short(data)}")
    spec = {
        "unit": lookup(UNITS, data.get("unit"), "兵種 unit"),
        "weapon": lookup(WEAPONS, data.get("weapon"), "武器 weapon"),
        "armor": lookup(ARMORS, data.get("armor") or "none", "鎧甲 armor"),
        "gear": lookup(GEARS, data.get("gear") or "none", "配件 gear"),
    }
    check_loadout(**spec)
    spec["soldiers"] = as_int(data.get("soldiers", 100), "人數 soldiers")
    if spec["soldiers"] < RULES["squad_min"]:
        raise RuleError(f"小隊至少要 {RULES['squad_min']} 人，收到 {spec['soldiers']}")
    spec["row"] = lookup(ROWS, data.get("row") or "front", "位置 row")
    return spec


def parse_army(data, faction, city):
    """解析一支部隊，回傳（名稱, 陣形, 小隊規格, 大將種類或 None, 警告）。單一小隊不合法時只剔除該小隊。"""
    if not isinstance(data, dict):
        raise RuleError(f"部隊必須是 dict，收到 {short(data)}")
    warnings = []
    formation, leader = data.get("formation") or "gyorin", data.get("leader")
    try:
        check_unlocked(faction, city, formation=lookup(FORMATIONS, formation, "陣形 formation"))
    except RuleError as err:
        warnings.append(f"{err}；改用魚鱗 gyorin")
        formation = "gyorin"
    if leader is not None:
        try:
            lookup(LEADERS, leader, "大將 leader")
        except RuleError as err:
            warnings.append(f"{err}；未任命")
            leader = None
    squads = data.get("squads")
    if not isinstance(squads, list) or not squads:
        raise RuleError("部隊的 squads 必須是非空的 list")
    if len(squads) > RULES["max_squads"]:
        warnings.append(f"每支部隊最多 {RULES['max_squads']} 支小隊，多出的已忽略")
    specs = []
    for index, item in enumerate(squads[:RULES["max_squads"]], 1):
        try:
            spec = parse_squad(item)
            check_unlocked(faction, city, **{slot: spec[slot] for slot in SLOTS})
            specs.append(spec)
        except RuleError as err:
            warnings.append(f"第 {index} 小隊無效：{err}")
    return data.get("name"), formation, specs, leader, warnings


def levied(unit, soldiers):
    """徵募這些人占用多少徵兵上限。"""
    return math.ceil(soldiers * UNITS[unit]["effects"].get("levy", 1))


def afford(faction, city, specs, room=None):
    """依序付款，資金或徵兵上限不夠時減員；減到不足最少人數的小隊剔除。回傳（買到的規格, 警告）。"""
    bought, notes = [], []
    for spec in specs:
        name = UNITS[spec["unit"]]["name"]
        price = unit_price(spec["unit"], spec["weapon"], spec["armor"], spec["gear"], faction, city)
        soldiers = min(spec["soldiers"], int(faction.gold / price + 1e-9))
        why = "資金"
        if room is not None and room < levied(spec["unit"], soldiers):
            soldiers, why = int(room / UNITS[spec["unit"]]["effects"].get("levy", 1)), "徵兵上限"
        if soldiers < RULES["squad_min"]:
            notes.append(f"{why}不足，未徵得{name} {spec['soldiers']} 人")
            continue
        if soldiers < spec["soldiers"]:
            notes.append(f"{why}不足，{name}由 {spec['soldiers']} 人減為 {soldiers} 人")
        cost = min(faction.gold, total_price(price, soldiers))
        faction.gold -= cost
        faction.stats["spent"] += cost
        faction.stats["raised"] += soldiers
        if room is not None:
            room -= levied(spec["unit"], soldiers)
        bought.append(dict(spec, soldiers=soldiers))
    return bought, notes


def form_army(faction, city, name, formation, specs):
    """用已付款的規格建立部隊。"""
    army = faction.new_army(name, formation, city.id)
    for spec in specs:
        army.add(spec, faction.training(city), faction.pride)
    army.food = army.stock(faction.bonus.get("food", 0))
    return army


def muster(faction, city, build, appoint):
    """依玩家 build() 的結果決定家風、稅率、研究順序並建立開局部隊，回傳警告清單。

    appoint（部隊, 大將種類）由 Match 提供，費用不足時丟出 RuleError。
    """
    armies = build.get("armies") if isinstance(build, dict) else build
    warnings = []
    if isinstance(build, dict):
        for key, table, what, use in (("doctrine", DOCTRINES, "家風 doctrine", faction.adopt),
                                      ("tax", REALM["tax"], "稅率 tax", lambda v: setattr(faction, "tax", v))):
            if build.get(key) is not None:
                try:
                    use(lookup(table, build[key], what))
                except RuleError as err:
                    warnings.append(str(err))
        if build.get("research") is not None:
            faction.queue, notes = parse_queue(build["research"])
            warnings += notes
    if not isinstance(armies, list):
        return [*warnings, "build() 必須回傳 {\"armies\": [...]}，本場以零部隊開局"]
    if len(armies) > faction.army_limit:
        warnings.append(f"最多 {faction.army_limit} 支部隊，多出的已忽略")
    for index, data in enumerate(armies[:faction.army_limit], 1):
        try:
            name, formation, specs, leader, notes = parse_army(data, faction, city)
        except RuleError as err:
            warnings.append(f"第 {index} 支部隊無效：{err}")
            continue
        bought, short_of = afford(faction, city, specs)
        warnings.extend(f"第 {index} 支部隊：{note}" for note in notes + short_of)
        if bought:
            army = form_army(faction, city, name, formation, bought)
            if leader:
                try:
                    appoint(army, leader)
                except RuleError as err:
                    warnings.append(f"第 {index} 支部隊：{err}")
    return warnings


def parse_queue(data):
    """研究順序：單一技術或 list，回傳（合法的技術, 警告）。"""
    data = [data] if isinstance(data, str) else data
    if not isinstance(data, list):
        return [], [f"research 必須是技術 id 或 list，收到 {short(data)}"]
    good, notes = [], []
    for item in data[:len(TECHS) * 2]:
        if isinstance(item, str) and item in TECHS:
            if item not in good:
                good.append(item)
        else:
            notes.append(f"技術 {short(item)} 不存在")
    return good, notes
