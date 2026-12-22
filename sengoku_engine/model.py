"""資料模型：小隊、部隊、城池、勢力，以及道具組合的驗證與費用計算。"""
from __future__ import annotations

import math

from .catalog import (ARMORS, EFFECTS, FORMATIONS, GEARS, MELEE_CLASSES, RULES, TERRAIN, UNITS,
                      WEAPON_CLASSES, WEAPONS)
from .worldmap import TRAITS

SLOTS = {"unit": UNITS, "weapon": WEAPONS, "armor": ARMORS, "gear": GEARS}
ROWS = ("front", "rear")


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
    text = "".join(ch for ch in value if ch.isprintable()).strip()
    return text[:limit] or default


def short(value):
    text = repr(value)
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


def unit_price(unit, weapon, armor, gear, trait=None):
    """每名士兵的費用（含裝備）。trait 為徵募城池的特產，可能有折扣。"""
    price = UNITS[unit]["cost"] + WEAPONS[weapon]["cost"] + ARMORS[armor]["cost"] + GEARS[gear]["cost"]
    discount = TRAITS[trait].get("discount") if trait else None
    if discount:
        kind, key, rate = discount
        hit = {"tag": key in UNITS[unit]["tags"], "class": WEAPONS[weapon]["class"] == key,
               "unit": unit == key}[kind]
        if hit:
            price *= rate
    return price


def total_price(price, soldiers):
    return int(math.ceil(price * soldiers - 1e-9))


class Squad:
    """一支小隊：同一兵種、同一套裝備。"""

    def __init__(self, sid, unit, weapon, armor, gear, soldiers, row):
        self.id = sid
        self.unit = unit
        self.weapon = weapon
        self.armor = armor
        self.gear = gear
        self.soldiers = soldiers
        self.row = row
        self.refresh()
        self.morale = float(self.max_morale)

    # 裝備改變時重算彙整後的效果
    def refresh(self):
        self.fx = {}
        for table, key in ((UNITS, self.unit), (WEAPONS, self.weapon), (ARMORS, self.armor), (GEARS, self.gear)):
            for name, value in table[key]["effects"].items():
                kind = EFFECTS[name][0]
                if name not in self.fx:
                    self.fx[name] = value
                elif kind == "mul":
                    self.fx[name] *= value
                elif kind == "add":
                    self.fx[name] += value
                elif kind == "army_min":
                    self.fx[name] = min(self.fx[name], value)
                elif kind == "army_max":
                    self.fx[name] = max(self.fx[name], value)
        self.u, self.w = UNITS[self.unit], WEAPONS[self.weapon]
        self.a, self.g = ARMORS[self.armor], GEARS[self.gear]
        self.melee = self.w["class"] in MELEE_CLASSES
        self.mounted = "mounted" in self.u["tags"]
        self.infiltrator = "infiltrator" in self.u["tags"]
        self.attack = (self.u["melee"] if self.melee else self.u["ranged"]) + self.w["attack"]
        self.weight = self.a["weight"] + self.w["weight"] + self.g["weight"]
        self.speed = max(1, self.u["speed"] - self.weight // 2)
        self.max_morale = self.u["morale"] + self.fx.get("morale", 0)
        self.reload = self.w["reload"]
        self.price = unit_price(self.unit, self.weapon, self.armor, self.gear)

    def mul(self, name):
        return self.fx.get(name, 1.0)

    def flag(self, name):
        return bool(self.fx.get(name))

    def defense(self, ranged, pierce=0.0):
        armor = self.a["ranged_def"] if ranged else self.a["melee_def"]
        return self.u["defense"] + armor * (1.0 - pierce)

    @property
    def power(self):
        """戰力估計值：只看兵力、攻防與士氣，不含相剋、地形與天候。"""
        defense = (self.defense(False) + self.defense(True)) / 2
        quality = math.sqrt(self.attack * self.mul("dealt") / self.reload * defense) / 10
        return self.soldiers * quality * (0.5 + 0.5 * self.morale / self.max_morale)

    @property
    def siege(self):
        return self.soldiers * (self.u["siege"] + self.w["siege"]) * self.mul("siege_mult") * 0.1

    @property
    def value(self):
        return self.soldiers * self.price

    def view(self):
        return {
            "id": self.id, "unit": self.unit, "weapon": self.weapon, "armor": self.armor, "gear": self.gear,
            "soldiers": self.soldiers, "row": self.row,
            "morale": round(self.morale, 1), "max_morale": self.max_morale,
            "mounted": self.mounted, "ranged": not self.melee, "weapon_class": self.w["class"],
            "power": round(self.power, 1),
        }


class Army:
    def __init__(self, aid, side, name, formation, city):
        self.id = aid
        self.side = side
        self.name = name
        self.formation = formation
        self.city = city            # 所在城池；在道路上時為 None
        self.road = None            # {"from", "to", "done", "length"}
        self.destination = None
        self.retreating = False
        self.moved = False
        self.squads = []
        self.next_squad = 1
        self.food = RULES["base_food"]

    def add(self, spec, soldiers=None):
        squad = Squad(f"{self.id}-{self.next_squad}", spec["unit"], spec["weapon"], spec["armor"],
                      spec["gear"], soldiers or spec["soldiers"], spec["row"])
        self.next_squad += 1
        self.squads.append(squad)
        return squad

    @property
    def soldiers(self):
        return sum(s.soldiers for s in self.squads)

    @property
    def speed(self):
        if not self.squads:
            return 1
        march = FORMATIONS[self.formation]["effects"].get("march", 0)
        return max(1, min(s.speed for s in self.squads) + march)

    @property
    def power(self):
        return sum(s.power for s in self.squads)

    @property
    def siege(self):
        return sum(s.siege for s in self.squads)

    @property
    def value(self):
        return sum(s.value for s in self.squads)

    @property
    def max_food(self):
        return RULES["base_food"] + self.best("army_food", 0, max)

    @property
    def stealth(self):
        return bool(self.squads) and all(s.flag("stealth") for s in self.squads)

    def best(self, effect, default, pick):
        """部隊層級（不疊加）的效果取最佳值。"""
        return pick([default] + [s.fx[effect] for s in self.squads if effect in s.fx])

    def view(self):
        return {
            "id": self.id, "name": self.name, "city": self.city,
            "road": dict(self.road) if self.road else None,
            "destination": self.destination, "retreating": self.retreating,
            "formation": self.formation, "speed": self.speed, "soldiers": self.soldiers,
            "power": round(self.power, 1), "siege": round(self.siege, 1),
            "food": self.food, "max_food": self.max_food,
            "squads": [s.view() for s in self.squads],
        }


class City:
    def __init__(self, cid, data, owner):
        self.id = cid
        self.name = data["name"]
        self.x, self.y = data["x"], data["y"]
        self.income = data["income"]
        self.max_defense = data["defense"]
        self.defense = float(data["defense"])
        self.recruit = data["recruit"]
        self.recruit_left = data["recruit"]
        self.terrain = data["terrain"]
        self.trait = data["trait"]
        self.owner = owner          # "west" / "east" / None
        self.neighbors = {}


class Faction:
    def __init__(self, side, name, author, capital):
        self.side = side
        self.name = name
        self.author = author
        self.capital = capital
        self.gold = RULES["start_gold"]
        self.armies = []
        self.next_army = 1
        self.kill_value = 0.0
        self.errors = []            # 上一天被拒絕的指令，會回報給玩家
        self.events = []            # 上一天與該玩家有關的事件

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

    def new_army(self, name, formation, city):
        prefix = "W" if self.side == "west" else "E"
        aid = f"{prefix}{self.next_army}"
        army = Army(aid, self.side, as_text(name, f"第{self.next_army}隊", 12), formation, city)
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
    spec["soldiers"] = as_int(data.get("soldiers", RULES["squad_max"]), "人數 soldiers")
    if not RULES["squad_min"] <= spec["soldiers"] <= RULES["squad_max"]:
        raise RuleError(f"小隊人數必須介於 {RULES['squad_min']}~{RULES['squad_max']}，收到 {spec['soldiers']}")
    row = data.get("row") or "front"
    if row not in ROWS:
        raise RuleError(f"row 必須是 front 或 rear，收到 {short(row)}")
    spec["row"] = row
    return spec


def parse_army(data):
    """解析一支部隊，回傳 （名稱, 陣形, 小隊規格, 警告）。單一小隊不合法時只剔除該小隊。"""
    if not isinstance(data, dict):
        raise RuleError(f"部隊必須是 dict，收到 {short(data)}")
    warnings = []
    formation = data.get("formation") or "gyorin"
    try:
        lookup(FORMATIONS, formation, "陣形 formation")
    except RuleError as err:
        warnings.append(f"{err}；改用魚鱗 gyorin")
        formation = "gyorin"
    squads = data.get("squads")
    if not isinstance(squads, list) or not squads:
        raise RuleError("部隊的 squads 必須是非空的 list")
    if len(squads) > RULES["max_squads"]:
        warnings.append(f"每支部隊最多 {RULES['max_squads']} 小隊，多出的已忽略")
    specs = []
    for index, item in enumerate(squads[:RULES["max_squads"]], 1):
        try:
            specs.append(parse_squad(item))
        except RuleError as err:
            warnings.append(f"第 {index} 小隊無效：{err}")
    return data.get("name"), formation, specs, warnings


def muster(faction, build):
    """依玩家 build() 的結果建立開局部隊，回傳警告清單。買不起的小隊會減員或剔除。"""
    warnings = []
    armies = build.get("armies") if isinstance(build, dict) else build
    if not isinstance(armies, list):
        return ["build() 必須回傳 {\"armies\": [...]}，本場以零部隊開局"]
    if len(armies) > RULES["max_armies"]:
        warnings.append(f"最多 {RULES['max_armies']} 支部隊，多出的已忽略")
    for index, data in enumerate(armies[:RULES["max_armies"]], 1):
        try:
            name, formation, specs, notes = parse_army(data)
        except RuleError as err:
            warnings.append(f"第 {index} 支部隊無效：{err}")
            continue
        warnings.extend(f"第 {index} 支部隊：{note}" for note in notes)
        affordable = []
        for spec in specs:
            price = unit_price(spec["unit"], spec["weapon"], spec["armor"], spec["gear"])
            soldiers = min(spec["soldiers"], int(faction.gold / price))
            if soldiers < RULES["squad_min"]:
                warnings.append(f"第 {index} 支部隊：資金不足，剔除 {UNITS[spec['unit']]['name']} 小隊")
                continue
            if soldiers < spec["soldiers"]:
                warnings.append(f"第 {index} 支部隊：資金不足，{UNITS[spec['unit']]['name']} 小隊減為 {soldiers} 人")
            faction.gold -= total_price(price, soldiers)
            affordable.append(dict(spec, soldiers=soldiers))
        if affordable:
            army = faction.new_army(name, formation, faction.capital)
            for spec in affordable:
                army.add(spec)
            army.food = army.max_food
    return warnings


def terrain_name(terrain):
    return TERRAIN[terrain]["name"]
