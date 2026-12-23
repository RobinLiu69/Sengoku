"""資料模型：小隊、部隊、城池、勢力，以及道具組合的驗證與費用計算。"""
from __future__ import annotations

import functools
import math

from .catalog import ARMORS, EFFECTS, FORMATIONS, GEARS, MELEE_CLASSES, RULES, UNITS, WEAPON_CLASSES, WEAPONS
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
        self.melee = self.w["class"] in MELEE_CLASSES
        self.mounted = "mounted" in self.u["tags"]
        self.infiltrator = "infiltrator" in self.u["tags"]
        self.attack = (self.u["melee"] if self.melee else self.u["ranged"]) + self.w["attack"]
        self.weight = self.a["weight"] + self.w["weight"] + self.g["weight"]
        self.speed = max(1, self.u["speed"] - self.weight // 2)
        self.max_morale = self.u["morale"] + fx.get("morale", 0)
        self.reload = self.w["reload"]
        self.price = unit_price(unit, weapon, armor, gear)
        defense = (self.defense(False) + self.defense(True)) / 2
        self.quality = math.sqrt(self.attack * fx.get("dealt", 1.0) / self.reload * defense) / 10   # 士氣全滿時的每人戰力
        self.siege = self.u["siege"] + self.w["siege"]

    def defense(self, ranged, pierce=0.0):
        armor = self.a["ranged_def"] if ranged else self.a["melee_def"]
        return self.u["defense"] + armor * (1.0 - pierce)


kit_for = functools.lru_cache(maxsize=None)(Kit)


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

    def refresh(self):
        """裝備改變時換上新的彙整數值；常用的直接放在小隊上，省去多一層查找。"""
        kit = self.kit = kit_for(self.unit, self.weapon, self.armor, self.gear)
        self.fx, self.u, self.w, self.a, self.g = kit.fx, kit.u, kit.w, kit.a, kit.g
        self.melee, self.mounted, self.infiltrator = kit.melee, kit.mounted, kit.infiltrator
        self.attack, self.weight, self.speed = kit.attack, kit.weight, kit.speed
        self.max_morale, self.reload, self.price = kit.max_morale, kit.reload, kit.price

    @property
    def loadout(self):
        return self.unit, self.weapon, self.armor, self.gear, self.row

    def absorb(self, soldiers, morale):
        """併入同裝備的士兵，士氣取人數加權平均。"""
        total = self.soldiers + soldiers
        self.morale = (self.morale * self.soldiers + morale * soldiers) / total
        self.soldiers = total

    def mul(self, name):
        return self.fx.get(name, 1.0)

    def flag(self, name):
        return bool(self.fx.get(name))

    @property
    def power(self):
        """戰力估計值：只看兵力、攻防與士氣，不含相剋、地形與天候。"""
        return self.soldiers * self.kit.quality * (0.5 + 0.5 * self.morale / self.max_morale)

    @property
    def siege(self):
        return self.soldiers * self.kit.siege * self.mul("siege_mult") * 0.1

    @property
    def value(self):
        return self.soldiers * self.price

    def view(self):
        return {
            "id": self.id, "unit": self.unit, "weapon": self.weapon, "armor": self.armor, "gear": self.gear,
            "soldiers": self.soldiers, "row": self.row,
            "morale": round(self.morale, 1), "max_morale": self.max_morale,
            "mounted": self.mounted, "ranged": not self.melee, "weapon_class": self.w["class"],
            "price": self.price, "power": round(self.power, 1),
        }


class Army:
    def __init__(self, aid, side, name, formation, city):
        self.id = aid
        self.side = side            # 所屬國家 id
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

    def add(self, spec):
        """加入新兵；部隊裡已有相同裝備與前後排的小隊時直接合併。"""
        key = (spec["unit"], spec["weapon"], spec["armor"], spec["gear"], spec["row"])
        for squad in self.squads:
            if squad.loadout == key:
                squad.absorb(spec["soldiers"], squad.max_morale)
                return squad
        if len(self.squads) >= RULES["max_squads"]:
            raise RuleError(f"{self.id} 已有 {RULES['max_squads']} 支小隊")
        squad = Squad(f"{self.id}-{self.next_squad}", spec["unit"], spec["weapon"], spec["armor"],
                      spec["gear"], spec["soldiers"], spec["row"])
        self.next_squad += 1
        self.squads.append(squad)
        return squad

    def take_in(self, squad):
        """接收從其他部隊改編過來的小隊。"""
        for own in self.squads:
            if own.loadout == squad.loadout:
                own.absorb(squad.soldiers, squad.morale)
                return
        if len(self.squads) >= RULES["max_squads"]:
            raise RuleError(f"{self.id} 已有 {RULES['max_squads']} 支小隊")
        squad.id = f"{self.id}-{self.next_squad}"
        self.next_squad += 1
        self.squads.append(squad)

    @property
    def soldiers(self):
        return sum([s.soldiers for s in self.squads])

    @property
    def speed(self):
        if not self.squads:
            return 1
        march = FORMATIONS[self.formation]["effects"].get("march", 0)
        return max(1, min([s.speed for s in self.squads]) + march)

    @property
    def power(self):
        return sum([s.power for s in self.squads])

    @property
    def siege(self):
        return sum([s.siege for s in self.squads])

    @property
    def value(self):
        return sum([s.value for s in self.squads])

    @property
    def max_food(self):
        return RULES["base_food"] + int(self.aura("army_food", 0) + 1e-9)

    @property
    def stealth(self):
        for squad in self.squads:
            if not squad.fx.get("stealth"):
                return False
        return bool(self.squads)

    def best(self, effect, default, pick):
        """部隊層級（不疊加）的效果取最佳值。"""
        return pick([default] + [s.fx[effect] for s in self.squads if effect in s.fx])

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
    def __init__(self, cid, data):
        self.id = cid
        self.name = data["name"]
        self.region = data["region"]
        self.x, self.y = data["x"], data["y"]
        self.income = data["income"]
        self.max_defense = data["defense"]
        self.recruit = data["recruit"]
        self.terrain = data["terrain"]
        self.trait = data["trait"]
        self.owner = None           # 國家 id；None 為中立
        self.neighbors = {}
        self.reset()

    def reset(self):
        self.defense = float(self.max_defense)
        self.recruit_left = self.recruit

    def make_home(self, owner):
        """成為某國居城：收入、城防與徵兵上限提高到至少居城水準，之後易主也不會改變。"""
        home = RULES["home"]
        self.income = max(self.income, home["income"])
        self.max_defense = max(self.max_defense, home["defense"])
        self.recruit = max(self.recruit, home["recruit"])
        self.owner = owner
        self.reset()


class Faction:
    def __init__(self, fid, name, author, home):
        self.id = fid
        self.name = name
        self.author = author
        self.home = home
        self.gold = RULES["start_gold"]
        self.armies = []
        self.next_army = 1
        self.alive = True
        self.fallen_day = None
        self.fallen_by = None
        self.rank = None
        self.errors = []            # 上一天被拒絕的指令，會回報給玩家
        self.events = []            # 上一天看得到的事件
        self.stats = {"raised": 0, "lost": 0, "killed": 0, "spent": 0, "wins": 0, "losses": 0, "draws": 0,
                      "starved": 0, "deserted": 0, "taken": 0, "fallen": 0}

    @property
    def soldiers(self):
        return sum([a.soldiers for a in self.armies])

    @property
    def value(self):
        """全軍（含裝備）的原價。"""
        return sum([a.value for a in self.armies])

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
        if len(self.armies) >= RULES["max_armies"]:
            raise RuleError(f"部隊數已達上限 {RULES['max_armies']}，請先用 merge 合併")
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
    row = data.get("row") or "front"
    if row not in ROWS:
        raise RuleError(f"row 必須是 front 或 rear，收到 {short(row)}")
    spec["row"] = row
    return spec


def parse_army(data):
    """解析一支部隊，回傳（名稱, 陣形, 小隊規格, 警告）。單一小隊不合法時只剔除該小隊。"""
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
        warnings.append(f"每支部隊最多 {RULES['max_squads']} 支小隊，多出的已忽略")
    specs = []
    for index, item in enumerate(squads[:RULES["max_squads"]], 1):
        try:
            specs.append(parse_squad(item))
        except RuleError as err:
            warnings.append(f"第 {index} 小隊無效：{err}")
    return data.get("name"), formation, specs, warnings


def afford(faction, specs, trait=None, room=None):
    """依序付款，資金或徵兵上限不夠時減員；減到不足最少人數的小隊剔除。回傳（買到的規格, 警告）。"""
    bought, notes = [], []
    for spec in specs:
        name = UNITS[spec["unit"]]["name"]
        price = unit_price(spec["unit"], spec["weapon"], spec["armor"], spec["gear"], trait)
        soldiers = min(spec["soldiers"], int(faction.gold / price + 1e-9))
        why = "資金"
        if room is not None and room < soldiers:
            soldiers, why = room, "徵兵上限"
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
            room -= soldiers
        bought.append(dict(spec, soldiers=soldiers))
    return bought, notes


def muster(faction, build):
    """依玩家 build() 的結果建立開局部隊，回傳警告清單。"""
    armies = build.get("armies") if isinstance(build, dict) else build
    if not isinstance(armies, list):
        return ["build() 必須回傳 {\"armies\": [...]}，本場以零部隊開局"]
    warnings = []
    if len(armies) > RULES["max_armies"]:
        warnings.append(f"最多 {RULES['max_armies']} 支部隊，多出的已忽略")
    for index, data in enumerate(armies[:RULES["max_armies"]], 1):
        try:
            name, formation, specs, notes = parse_army(data)
        except RuleError as err:
            warnings.append(f"第 {index} 支部隊無效：{err}")
            continue
        bought, short_of = afford(faction, specs)
        warnings.extend(f"第 {index} 支部隊：{note}" for note in notes + short_of)
        if bought:
            army = faction.new_army(name, formation, faction.home)
            for spec in bought:
                army.add(spec)
            army.food = army.max_food
    return warnings
