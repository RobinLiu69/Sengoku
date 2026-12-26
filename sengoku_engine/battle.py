"""會戰模擬：多國部隊在同一處（城池、道路或海上）逐回合交戰，各國每回合同時下令、同時結算。

所有規則只看「人數比例」，不看絕對人數：一萬人打一萬人與一百人打一百人，過程相同；
把一支大隊拆成許多小隊（或反過來）不會得到額外好處。
"""
from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass

from .catalog import (ACTIONS, FORMATIONS, NIGHT, ROUGH, ROWS, RULES, STAMINA, TACTICS, TERRAIN, VS_ARMOR, WEATHER, WET)
from .model import FULL_STAMINA, RuleError, kit_for, short
from .realm import HIRED, PACES, SHIPS

RATES = {}              # {（天候, 地形）: {（攻方條件, 守方條件, 動作, 守方動作…）: per_man 中與個別小隊狀況無關的部分}}，所有會戰共用
CONDITIONS = {}         # 戰鬥條件（裝備、陣形、大將、是否在後排、是否突擊過）的編號
MAX_RATES = 200000      # 快取筆數上限，超過就清空重來
MAX_NOTES = 20          # 每回合最多回報幾個寫錯的小隊名稱
CODES = {"attack": "a", "charge": "c", "guard": "g", "flank": "f", "volley": "v", "skirmish": "s", "feint": "n",
         "fire": "i", "rally": "r", "shift": "h", "stand": "d", "retreat": "x", "wait": "w", "reload": "l"}      # 回放用的動作代碼
SHOCKS = {"charge": TACTICS["charge_shock"], "flank": TACTICS["flank_shock"], "volley": TACTICS["volley_shock"]}
IDLE = ("shift", "retreat", "rally", "feint")       # 不攻擊的動作


def crowd(extra, size, width):
    """目標有 size 人時，extra 人圍攻相當於多少「全效率」的人；width 是戰場正面（TERRAIN 的 width）。"""
    total, low = 0.0, 0
    for rate in width:
        if extra <= low:
            break
        total += rate * (min(extra, low + size) - low)
        low += size
    return total


def afloat(army):
    """海上部隊的船艦品質，回傳（攻擊倍率, 防禦倍率, 不怕火的比例）。"""
    crew = {kind: SHIPS[kind]["crew"] * count for kind, count in army.ships.items()}
    left, attack, defense, safe = army.soldiers, 0.0, 0.0, 0
    total = max(1, left)
    for kind in sorted(crew, key=lambda k: -SHIPS[k]["attack"]):
        men, ship = min(left, crew[kind]), SHIPS[kind]
        left -= men
        attack, defense = attack + men * ship["attack"], defense + men * ship["defense"]
        safe += men if ship.get("fireproof") else 0
    return (attack + left * HIRED["attack"]) / total, (defense + left * HIRED["defense"]) / total, safe / total


@dataclass
class Site:
    """交戰地點。"""
    name: str
    terrain: str
    weather: str
    temperature: int = 15
    defender: str | None = None     # 守城方的國家 id
    wall: float = 0.0               # 守城方少受的傷害（已計入目前城防）
    city: object = None
    road: dict | None = None
    night: bool = False             # 夜戰


class Lazy(Mapping):
    """{國家 id: state}，查詢時才計算；沒有寫該函式的國家就不必準備資料。"""

    def __init__(self, sides, make):
        self.sides, self.make = sides, make

    def __getitem__(self, side):
        return self.make(side)

    def __iter__(self):
        return iter(self.sides)

    def __len__(self):
        return len(self.sides)


class Fighter:
    """小隊在一場會戰中的狀態。"""

    def __init__(self, squad, army, bonus, site, works=0.0):
        self.squad, self.army = squad, army
        self.kit = kit = squad.kit
        self.side = army.side
        self.id = squad.id
        self.row = squad.row
        self.start = squad.soldiers
        self.status = "active"      # active / routed / withdrawn
        self.cooldown = 0
        self.charged = False
        self.do = "wait"
        self.last = None            # 上一回合的動作
        self.target = None
        self.aimed = False          # 目標是否由玩家指定
        self.kills = 0.0            # 整場殺傷
        self.left = None            # 離開戰場（潰逃或撤退）的回合
        self.hunted = 0             # 戰敗後被追擊而損失的人數
        self.vowed = False          # 已經下令死守：不會潰逃，也不能再撤退
        self.trace = ""             # 每回合動作的代碼
        self.stamina = FULL_STAMINA
        self.disordered = False     # 混亂：這回合造成傷害較低、受到傷害較高
        self.stumbled = False       # 下回合將陷入混亂
        self.burning = 0            # 還會燒幾回合
        self.exposed = 1.0          # 本回合額外的受傷倍率（變陣、奇襲）
        self.hidden = False         # 在後排且受前排掩護；由 Battle.refresh() 更新
        self.resting = False        # 預備隊，而且前面有足夠的人擋著；由 Battle.refresh() 更新
        self.condition = 0          # 目前戰鬥條件的編號；由 Battle.refresh() 更新

        # 整場不變的個別倍率：練度、國家加成、城牆、有無移動、船艦
        skill = 1 + RULES["training"]["effect"] * squad.training
        self.edge = skill * (1 + bonus.get(kit.weapon_class, 0) + (bonus.get("horse", 0) if kit.mounted else 0))
        self.ward = (1 + bonus.get("taken", 0)) / skill
        self.fireproof = 0.0
        self.width = TERRAIN[site.terrain]["width"]                 # 圍攻這支小隊的效率
        if site.terrain == "sea":
            attack, defense, self.fireproof = afloat(army)
            self.edge *= attack * (1 + bonus.get("sea", 0)) * kit.fx.get("sea", 1)
            self.ward /= defense
        else:
            if not army.moved:
                self.ward *= RULES["dug_in"]
            if site.defender == self.side:
                self.ward *= 1 - site.wall
                if site.wall:               # 攻城的人要從缺口、城門與梯子進去，擠不進太多人
                    gap = max(0.0, 1 - RULES["breach"] * site.wall)
                    self.width = [self.width[0], *(w * gap for w in self.width[1:])]
                self.edge *= kit.fx.get("home", 1)
            if works and not (site.defender == self.side and site.wall):        # 野戰築陣：壕溝與柵欄
                self.ward *= 1 - RULES["works"]["shield"] * works
                self.width = [self.width[0], *(w * (1 - RULES["works"]["gap"] * works) for w in self.width[1:])]

        # 反擊突擊時用的裝備：靠馬防柵反擊的弓砲手視為持素槍，與手上的武器和裝填無關
        self.pike, self.pike_edge = kit, 1.0
        if kit.braced and not kit.melee:
            self.pike = kit_for(squad.unit, "yari", squad.armor, squad.gear)
            self.pike_edge = (1 + bonus.get("polearm", 0)) / (1 + bonus.get(kit.weapon_class, 0))
            if site.terrain == "sea":
                self.pike_edge *= self.pike.fx.get("sea", 1) / kit.fx.get("sea", 1)
        self.settle()

    def settle(self):
        """依體力與混亂更新這回合的攻守倍率。"""
        tired = TACTICS["tired"]
        self.force = self.edge * (tired + (1 - tired) * self.stamina / FULL_STAMINA)
        self.frail = self.ward * self.exposed
        if self.disordered:
            self.force *= TACTICS["disorder_dealt"]
            self.frail *= TACTICS["disorder_taken"]

    @property
    def active(self):
        return self.status == "active"


class Battle:
    def __init__(self, site, armies, hostile, rng, ask, note, bonuses=None, surprised=None, permits=None, trap=None,
                 works=None, blind=()):
        """armies: {國家 id: [Army]}；hostile: {國家 id: 敵對國家 id 的集合}；bonuses: {國家 id: 國家加成}
        trap：{國家 id: 追擊損失倍率}，退路被切斷時大於 1
        works：{部隊 id: 築陣完成的比例}
        surprised：{被奇襲的國家: 奇襲的程度 0~1}；blind：看不清對方、自己卻被看清的國家；permits（國家, 陣形）檢查能否使用該陣形，不行時丟出 RuleError
        ask（{國家: state}） 取得各國命令，state 在查詢時才計算；note（國家, text） 回報錯誤。
        """
        self.site = site
        self.sides = list(armies)
        self.armies = {a.id: a for side in self.sides for a in armies[side]}
        self.hostile = hostile
        self.rng, self.ask, self.note, self.permits = rng, ask, note, permits
        self.round = 0
        self.trap = trap or {}
        self.rates = RATES.setdefault((site.weather, site.terrain, site.night), {})
        self.bonuses = bonuses or {}
        works = works or {}
        chosen, self.spare = self.deploy(armies)
        self.fighters = {side: [Fighter(s, a, self.bonuses.get(side, {}), site, works.get(a.id, 0.0)) for a, s in chosen[side]]
                         for side in self.sides}
        self.everyone = [f for side in self.sides for f in self.fighters[side]]
        self.start = {side: sum(f.start for f in self.fighters[side]) for side in self.sides}
        self.fronts = {side: sum(f.start for f in self.fighters[side] if f.row == "front") for side in self.sides}
        self.auras = {id(a): self.aura(a) for side in self.sides for a in armies[side]}
        self.power = {side: round(sum(f.squad.power for f in self.fighters[side])) for side in self.sides}
        self.cornered = {side for side in self.sides                    # 以寡擊眾的一方
                         if self.power[side] < TACTICS["cornered"] * sum(self.power[foe] for foe in self.sides if foe in hostile[side])}
        self.surprised = {side: degree for side, degree in (surprised or {}).items()
                          if not all(a.leader and a.leader.data.get("cunning") for a in armies[side])}
        self.blind = set(blind)
        for f in self.everyone:
            f.exposed = self.fog(f, 1)
            if f.army.pace == "forced":
                f.stamina = float(PACES["forced"]["stamina"])
            if f.side in self.surprised:
                degree = self.surprised[f.side]
                f.exposed *= 1 + (TACTICS["surprise_taken"] - 1) * degree
                if not f.squad.flag("fearless"):
                    f.squad.morale = max(1.0, f.squad.morale - TACTICS["surprise_morale"] * degree)
            f.settle()
        self.fire = WEATHER[site.weather]["fire"] * TERRAIN[site.terrain]["fire"]
        self.refresh()
        self.series, self.guard = [self.headcount()], [self.guarding()]
        self.duels, self.dueled = [], set()     # 一騎討的紀錄；本場已經單挑（或叫陣）過的部隊

    def fog(self, f, turn):
        """敵情不明的一方，最初幾回合受到較多傷害。"""
        return TACTICS["blind_taken"] if f.side in self.blind and turn <= TACTICS["blind_rounds"] else 1.0

    @staticmethod
    def deploy(armies):
        """戰場容不下太多旗號：每方由戰力最高的小隊上場，其餘留在後方。回傳（{國家: [（部隊, 小隊)]}, {國家: 留在後方的同樣兩項}）。"""
        rule, chosen, spare = RULES["field"], {}, {}
        room = min(rule["side"], max(rule["least"], rule["all"] // len(armies)))
        for side, group in armies.items():
            rows = [(a, s) for a in group for s in a.squads]
            spare[side] = []
            if len(rows) > room:
                best = {id(s) for _, s in sorted(rows, key=lambda row: (-row[1].power, row[1].id))[:room]}
                spare[side] = [row for row in rows if id(row[1]) not in best]
                rows = [row for row in rows if id(row[1]) in best]
            chosen[side] = rows
        return chosen, spare

    def scatter(self, side, before, after):
        """戰敗時，沒上場的人跟著潰散，損失的比例和上場的人相同。回傳（原本的人數, 剩下的人數）。"""
        men = 0
        for army, s in self.spare[side]:
            lost = s.soldiers - round(s.soldiers * after / max(1, before))
            men += s.soldiers
            s.soldiers -= lost
            army.record["lost"] += lost
            s.morale = max(1.0, min(s.morale, s.max_morale * TACTICS["rout_morale"]))
        return men, sum(s.soldiers for _, s in self.spare[side])

    # ---------------------------------------------------------------- 狀態查詢
    @staticmethod
    def aura(army):
        """全軍士氣損失的倍率：陣太鼓與旗本、陣形、大將。"""
        return (army.aura("army_morale", 1.0) * FORMATIONS[army.formation]["effects"].get("morale_taken", 1)
                * (army.leader.battle("morale_taken") if army.leader else 1.0))

    def refresh(self):
        """重算各方在場小隊、後排是否受到掩護、側翼是否失守，以及每支小隊能打的敵人。"""
        self.actives = {}
        self.exposed = {}           # 沒有掩護、人人都打得到的小隊
        self.hollow = set()         # 側翼太多、前排太少：中央空虛的一方
        wings, ranks = {}, {}
        for side in self.sides:
            squads = self.actives[side] = [f for f in self.fighters[side] if f.status == "active"]
            men = dict.fromkeys(ROWS, 0)
            for f in squads:
                men[f.row] += f.squad.soldiers
            if not men["front"] and not men["wing"]:        # 沒有人頂在前面：預備隊自動補上
                for f in squads:
                    if f.row == "reserve":
                        f.row = "front"
                        men["front"] += f.squad.soldiers
                men["reserve"] = 0
            wings[side], ranks[side] = men["wing"], men
            if men["wing"] > men["front"] * RULES["centre"]:
                self.hollow.add(side)
        for side, men in ranks.items():
            squads, line = self.actives[side], men["front"] + men["wing"]
            against = sum([ranks[foe]["front"] + ranks[foe]["wing"] for foe in self.sides if foe in self.hostile[side]])
            holding = line * RULES["overrun"] >= against    # 敵軍圍上來還有剩，就會越過前面的人
            covered = holding and men["front"] > 0 and men["front"] * RULES["screen"] >= men["rear"]
            shielded = holding and line * RULES["screen"] >= men["reserve"]
            for f in squads:
                f.hidden = covered and f.row == "rear"
                f.resting = shielded and f.row == "reserve"
            self.exposed[side] = [f for f in squads if not f.hidden and not f.resting]
        self.foes, self.front_foes, self.outflanked = {}, {}, set()
        for side in self.sides:
            rivals = [foe for foe in self.sides if foe in self.hostile[side]]
            self.foes[side] = [f for foe in rivals for f in self.actives[foe] if not f.resting]
            self.front_foes[side] = [f for foe in rivals for f in self.exposed[foe]]
            against = sum([wings[foe] for foe in rivals])
            if against and wings[side] * RULES["wing_screen"] < against:
                self.outflanked.add(side)
        self.identify()

    def identify(self):
        """更新每支小隊的戰鬥條件編號；陣形改變時也要重算。"""
        for side in self.sides:
            for f in self.actives[side]:
                f.condition = self.condition_of(f)
        self.views = {}             # 本回合已算好的小隊資料與戰力

    def condition_of(self, f):
        leader = f.army.leader
        key = (f.kit, f.army.formation, leader and (leader.kind, leader.level), f.hidden, f.charged, f.side in self.cornered)
        return CONDITIONS.get(key) or CONDITIONS.setdefault(key, len(CONDITIONS) + 1)

    def headcount(self):
        return {side: sum([f.squad.soldiers for f in self.actives[side]]) for side in self.sides}

    def guarding(self):
        """各方拖得住追兵的人數：死守的小隊一人抵數人。"""
        return {side: sum([f.squad.soldiers * (TACTICS["stand_cover"] if f.vowed else 1) for f in self.actives[side]]) for side in self.sides}

    def can_strike(self, f):
        """這回合是否能出手（第 1 回合為接近階段；鐵砲與齊射後需裝填；預備隊不參戰）。"""
        if f.cooldown > 0 or f.row == "reserve":
            return False
        return self.round > 1 or not f.kit.melee or f.kit.agile


    def targets(self, att, do):
        """打得到的敵人；前排全滅或人數太少時，後排與預備隊視同前排。"""
        if do == "flank":
            return self.foes[att.side]
        if att.hidden and not att.squad.w["rear_power"]:
            return []
        if att.squad.w["vs_rear"] > 0:
            return self.foes[att.side]
        if att.row == "wing" and self.outflanked:
            return [t for t in self.foes[att.side] if not t.hidden or t.side in self.outflanked]
        return self.front_foes[att.side]

    # ---------------------------------------------------------------- 傷害公式
    def per_man(self, att, tgt, do, estimate=False):
        """每名攻擊者的期望殺傷。estimate=True 時不洩漏敵方本回合命令。"""
        theirs = None if estimate else tgt.do
        around = tgt.hidden and att.row == "wing" and tgt.side in self.outflanked
        hollow = tgt.side in self.hollow
        key = (att.condition, tgt.condition, do, theirs, around, hollow)
        rate = self.rates.get(key)
        if rate is None:
            if len(self.rates) >= MAX_RATES:
                self.rates.clear()
            rate = self.rates[key] = self.base_rate(att, tgt, do, theirs, around, hollow, att.side in self.cornered)
        if do == "flank" and not estimate and tgt.hidden:
            rate *= 1 - (1 - TACTICS["flank_blocked"]) * self.screen(tgt.side)
        return rate * att.force * tgt.frail

    def base_rate(self, att, tgt, do, theirs, around, hollow, cornered):
        """與個別小隊狀況（練度、體力、混亂、城牆…）無關的傷害；theirs 是守方本回合動作，未知則為 None。

        結果會依 per_man() 的 key 快取：這裡若用到新的條件，key 也要跟著加。
        """
        s, t, fx, tx = att.kit, tgt.kit, att.kit.fx, tgt.kit.fx
        ranged, cls = not s.melee, s.weapon_class
        ours, theirs_form = att.army.formation, tgt.army.formation
        mine, foes = FORMATIONS[ours]["effects"], FORMATIONS[theirs_form]["effects"]
        lead, foe_lead = att.army.leader, tgt.army.leader
        m = TACTICS["hollow_taken"] if hollow else 1.0
        if around:
            m *= TACTICS["envelop"]
        elif do != "flank":
            if att.hidden:
                m *= s.w["rear_power"]
            if tgt.hidden:
                m *= s.w["vs_rear"] * fx.get("lob", 1)
        # 裝備與兵種相剋
        m *= fx.get("dealt", 1) * VS_ARMOR[cls][t.style]
        m *= fx.get("vs_mounted", 1) if t.mounted else fx.get("vs_foot", 1)
        m *= fx.get("vs_heavy", 1) if t.kind == "heavy" else fx.get("vs_missile", 1) if t.kind == "missile" else 1
        m *= tx.get("ranged_taken" if ranged else "melee_taken", 1) * tx.get(cls + "_taken", 1)
        # 陣形與大將
        kind = "ranged_dealt" if ranged else "melee_dealt"
        m *= mine.get("dealt", 1) * mine.get(kind, 1) * foes.get("taken", 1)
        m *= mine.get("desperate", 1) * fx.get("desperate", 1) if cornered else 1
        m *= TACTICS["formation_edge"] if theirs_form in FORMATIONS[ours]["beats"] else 1
        sea = self.site.terrain == "sea"
        m *= mine.get("sea_dealt" if sea else "land_dealt", 1) * (foes.get("sea_taken", 1) if sea else 1)
        if not ranged:
            m *= foes.get("melee_taken", 1)
        if lead:
            m *= lead.battle(kind) * (lead.battle("horse_dealt") if s.mounted else 1) * (lead.battle("sea_dealt") if sea else 1)
            m *= lead.battle("flank_dealt") if do == "flank" else 1
        if foe_lead:
            m *= foe_lead.battle("taken")
        # 攻方動作
        guarding = theirs == "guard"
        if do == "charge":
            m *= foes.get("charge_taken", 1)
            if not (guarding and t.braced):
                m *= mine.get("charge_dealt", 1) * (lead.battle("charge_dealt") if lead else 1)
                m *= TACTICS["recharge"] if att.charged else TACTICS["charge"] * fx.get("charge", 1)
        elif do == "flank":
            m *= TACTICS["flank"] * fx.get("flank", 1) * mine.get("flank_dealt", 1)
            m *= foes.get("flank_taken", 1) * tx.get("flank_taken", 1)
        elif do == "volley":
            m *= TACTICS["volley"] * fx.get("volley", 1)
        elif do in ("guard", "skirmish", "fire", "stand"):
            m *= TACTICS[do]
        # 守方動作
        if guarding:
            m *= TACTICS["guard_ranged_taken" if ranged else "guard_melee_taken"]
        elif theirs in ("charge", "skirmish", "feint", "stand"):
            m *= TACTICS[theirs + "_taken"]
        elif theirs in ("shift", "rally"):
            m *= TACTICS["exposed_taken"]
        elif theirs == "retreat":
            m *= TACTICS["retreat_taken"]
        m *= self.environment(s, do)
        return TACTICS["kill_rate"] * s.attack / t.defense(ranged, s.w["pierce"]) * m

    def environment(self, kit, do):
        """天候與地形的影響。"""
        weather, terrain = self.site.weather, self.site.terrain
        mods = [TERRAIN[terrain]["mods"]]
        if not (weather in ("rain", "storm") and kit.fx.get("no_rain")):
            mods.append(WEATHER[weather]["mods"])
        if self.site.night:
            mods.append(NIGHT)
        m = 1.0
        for table in mods:
            m *= table.get(kit.weapon_class, 1) * table.get(do, 1) * table.get(kit.kind, 1)
        if terrain in ROUGH:
            m *= kit.fx.get("rough", 1)
        elif terrain in WET:
            m *= kit.fx.get("wet", 1)
        return m

    def expected(self, att, tgt, do, estimate=False):
        """只有這支小隊打這個目標時的期望殺傷人數。"""
        size = tgt.squad.soldiers
        return min(size, crowd(att.squad.soldiers, size, tgt.width) * self.per_man(att, tgt, do, estimate))

    def screen(self, side):
        """前面堅守的人替後排擋住迂迴的程度（0~1）：人數比照前排掩護後排。"""
        guards = sum([f.squad.soldiers for f in self.exposed[side] if f.do == "guard" and f.row != "reserve"])
        rear = sum([f.squad.soldiers for f in self.actives[side] if f.row == "rear"])
        return min(1.0, guards * RULES["screen"] / max(1, rear))

    def fire_chance(self, f):
        leader = f.army.leader
        return min(0.95, self.fire * (1.4 if leader and leader.data.get("cunning") else 1.0))

    # ---------------------------------------------------------------- 命令
    def state_for(self, side):
        def common(f):
            """敵我雙方都看得到的欄位，以及未四捨五入的戰力；同一回合只算一次。"""
            if f not in self.views:
                view = dict(f.squad.view())
                view.update(army=f.army.id, formation=f.army.formation, row=f.row, start_soldiers=f.start,
                            last_order=f.last, vowed=f.vowed, stamina=round(f.stamina), disordered=f.disordered, burning=f.burning > 0)
                self.views[f] = view, f.squad.power
            return self.views[f]

        def own(f):
            targets = self.targets(f, "attack") if self.can_strike(f) else ()
            return {**common(f)[0], "reload_left": f.cooldown, "charged": f.charged,
                    "targets": {t.id: round(self.expected(f, t, "attack", True), 1) for t in targets}}

        rivals = [foe for foe in self.sides if foe in self.hostile[side]]
        mine, theirs = self.actives[side], [f for foe in rivals for f in self.actives[foe]]
        site = self.site
        press, ground = self.chase(side, mine)
        chiefs = {s: [dict(a.leader.view(), army=a.id, faction=s, dueled=a.id in self.dueled) for a in self.generals(s)] for s in (side, *rivals)}
        return {
            "round": self.round, "max_rounds": RULES["battle_rounds"],
            "city": site.city.id if site.city else None, "road": site.road, "place": site.name,
            "terrain": site.terrain, "weather": site.weather, "temperature": site.temperature,
            "defending": site.defender == side, "wall": round(site.wall, 3), "night": site.night,
            "my_leaders": chiefs[side], "enemy_leaders": [x for foe in rivals for x in chiefs[foe]],
            "surprised": side in self.surprised, "blind": side in self.blind,
            "fire_chance": round(self.fire, 2),
            "retreat_loss": round(sum([f.squad.soldiers * self.pursued(f, press, ground, "withdrawn") for f in mine])
                                  / max(1, sum([f.squad.soldiers for f in mine])), 3),
            "outflanked": side in self.outflanked, "enemy_outflanked": any(foe in self.outflanked for foe in rivals),
            "hollow": side in self.hollow, "enemy_hollow": any(foe in self.hollow for foe in rivals),
            "my_power": round(sum([common(f)[1] for f in mine]), 1),
            "enemy_power": round(sum([common(f)[1] for f in theirs]), 1),
            "my_squads": [own(f) for f in mine],
            "enemy_squads": [{**common(f)[0], "faction": f.side} for f in theirs],
        }

    def change_formation(self, side, wanted):
        """battle() 回傳的 "formation"：陣形 id（所有部隊）或 {部隊 id: 陣形}。變陣的部隊本回合較脆弱。"""
        table = wanted if isinstance(wanted, dict) else {a.id: wanted for a in self.armies.values() if a.side == side}
        for aid, formation in list(table.items())[:RULES["max_armies"]]:
            army = self.armies.get(aid) if isinstance(aid, str) else None
            try:
                if army is None or army.side != side:
                    raise RuleError(f"找不到我方部隊 {short(aid)}")
                if not isinstance(formation, str) or formation not in FORMATIONS:
                    raise RuleError(f"陣形 {short(formation)} 不存在")
                if formation == army.formation:
                    continue
                if self.permits:
                    self.permits(side, formation)
            except RuleError as err:
                self.note(side, f"會戰變陣無效：{err}")
                continue
            army.formation = formation
            self.auras[id(army)] = self.aura(army)
            for f in self.fighters[side]:
                if f.army is army:
                    f.exposed *= TACTICS["regroup_taken"]
                    f.settle()

    def give_orders(self, side, orders):
        """套用玩家命令；沒有命令或命令無效的小隊改用預設戰術。"""
        known = {f.id for f in self.fighters[side]} | {"all", "formation", "duel"}
        for key in [key for key in orders if key not in known][:MAX_NOTES]:
            self.note(side, f"battle()：沒有小隊 {short(key)}")
        plan = {}
        for f in self.actives[side]:
            order = orders.get(f.id, orders.get("all"))
            try:
                plan[f] = self.parse_order(f, order) if order is not None else self.default_order(f)
            except RuleError as err:
                self.note(side, f"會戰命令無效（{f.id}）：{err}；改用預設戰術")
                plan[f] = self.default_order(f)
        return plan

    def parse_order(self, f, order):
        """回傳（動作, 目標或要換到的排, 是否由玩家指定）。"""
        if isinstance(order, str):
            order = {"do": order}
        if not isinstance(order, dict):
            raise RuleError(f"命令必須是 dict，收到 {short(order)}")
        do, kit = order.get("do", "attack"), f.kit
        if not isinstance(do, str) or do not in ACTIONS:
            raise RuleError(f"動作 {short(do)} 不存在，可用：{', '.join(ACTIONS)}")
        if do == "charge" and not kit.melee:
            raise RuleError("charge 需要近戰武器")
        if do == "volley" and kit.melee:
            raise RuleError("volley 需要遠程武器")
        if do == "flank" and not kit.agile:
            raise RuleError("flank 限騎馬兵種與忍者")
        if do == "skirmish" and not kit.skirmisher:
            raise RuleError("skirmish 限早馬、流鏑馬與蝦夷弓手")
        if do == "feint" and kit.kind not in ("light", "horse", "shadow"):
            raise RuleError("feint 限輕步兵、騎馬兵種與忍者")
        if do == "fire" and not kit.fx.get("ignite"):
            raise RuleError("fire 需要火矢、焙烙玉或棒火矢")
        if f.vowed and do not in ("stand", "attack", "guard", "charge", "volley", "fire", "rally"):
            raise RuleError("已經下令死守的小隊不能離開")
        if do == "stand" and not f.vowed:
            standing = sum([x.start for x in self.fighters[f.side] if x.vowed])
            if standing + f.start > TACTICS["stand_share"] * self.start[f.side]:
                raise RuleError(f"死守的人數不能超過我軍的 {TACTICS['stand_share']:.0%}")
            f.vowed = True
        if do == "retreat" and FORMATIONS[f.army.formation]["effects"].get("no_retreat"):
            raise RuleError("背水之陣不能撤退")
        if do == "shift":
            row = order.get("row", "rear" if f.row == "front" else "front")
            if not isinstance(row, str) or row not in ROWS:
                raise RuleError(f"row 必須是 {' / '.join(ROWS)}，收到 {short(row)}")
            return do, row, True
        if do in IDLE:
            return do, None, False
        options = self.targets(f, do)
        target = order.get("target")
        if target is not None:
            foe = [t for side in self.hostile[f.side] for t in self.fighters.get(side, ()) if t.id == target]
            if not foe:
                raise RuleError(f"目標 {short(target)} 不存在")
            if foe[0] in options:
                return do, foe[0], True
            # 目標已潰逃或打不到：自動改打最佳目標
        return do, self.best_target(f, do, options), False

    def best_target(self, f, do, options):
        """戰果最高的目標，同分取最前面的；沒有可打的目標則為 None。"""
        best, top = None, None
        for t in options:
            score = self.worth(f, t, do)
            if best is None or score > top:
                best, top = t, score
        return best

    def merit(self, f, t, do):
        """每名攻擊者打這個目標的預估戰果（以殺傷敵兵的原價計）。"""
        score = self.per_man(f, t, do, True) * t.squad.price
        if do == "charge":
            score *= 0.6 if t.kit.braced else 0.9
        return score

    def worth(self, f, t, do):
        return crowd(f.squad.soldiers, t.squad.soldiers, t.width) * self.merit(f, t, do)

    def default_order(self, f):
        """預設戰術：挑期望戰果最高的攻擊；能放火時放火；後排近戰兵與預備隊在前排薄弱時遞補。"""
        kit = f.kit
        if f.row == "reserve":
            front = sum(x.squad.soldiers for x in self.actives[f.side] if x.row == "front")
            thin = not f.resting or front < 0.6 * self.fronts[f.side] or self.round >= RULES["battle_rounds"] // 2
            return ("shift", "front", True) if thin else ("guard", None, False)
        if f.hidden and not f.squad.w["rear_power"] and not kit.agile:
            squads = self.actives[f.side]
            thin = 2 * sum(x.squad.soldiers for x in squads if x.row == "front") < sum(x.squad.soldiers for x in squads)
            return ("shift", "front", True) if self.round > 1 and thin else ("guard", None, False)
        if self.round == 1 and not self.can_strike(f):
            return "guard", None, False         # 接近階段還打不到人，先穩住陣腳
        if kit.fx.get("ignite") and f.last != "fire" and self.fire_chance(f) >= 0.5 and self.can_strike(f):
            fresh = [t for t in self.targets(f, "fire") if not t.burning and t.squad.soldiers * 0.4 <= f.squad.soldiers]
            if fresh:
                return "fire", max(fresh, key=lambda t: t.squad.value), False
        actions = ["attack"]
        if kit.melee and not f.charged and not f.hidden:
            actions.append("charge")
        if kit.agile:
            actions.append("flank")
        if kit.skirmisher and f.stamina > 20 and not kit.melee:
            actions = ["skirmish"]              # 邊跑邊射，不與敵人糾纏
        best, choice = None, ("guard", None, False)
        for do in actions:
            for target in self.targets(f, do):
                score = self.worth(f, target, do)
                if best is None or score > best:
                    best, choice = score, (do, target, False)
        return choice

    # ---------------------------------------------------------------- 主流程
    def contested(self):
        """還有敵對雙方同時在場。"""
        standing = [side for side in self.sides if self.actives[side]]
        return any(b in self.hostile[a] for a in standing for b in standing)

    def run(self):
        while self.round < RULES["battle_rounds"] and self.contested():
            self.play_round()
        return self.finish()

    def allocate(self, strikers):
        """分配人力：每個目標最多容納其人數 3 倍的攻擊者，圍攻的人越多效率越低（依地形正面）。

        沒有指定目標的小隊會自行分散到戰果最好的位置，所以把大隊拆成小隊不會占到便宜。

        回傳 [（攻擊者, 目標, 動作, 投入人數, 期望殺傷）]。
        """
        engaged, planned, blows = {}, {}, {}
        share = {}                              # 目標目前輪到第幾倍的攻擊者、效率剩多少；沒列出的是還沒人打
        free = {f: f.squad.soldiers for f in strikers}

        def strike(f, target):
            size, there, killed = target.squad.soldiers, engaged.get(target, 0), planned.get(target, 0.0)
            rates = target.width
            rate = share.get(target, rates[0]) * self.per_man(f, target, f.do)
            men = min(free[f], (there // size + 1) * size - there)      # 這一層還站得下的人數
            if rate <= 0:
                return False
            if killed + men * rate > size:      # 用不到這麼多人就能全滅
                men = min(men, max(1, int((size - killed) / rate)))
            value = min(men * rate, size - killed)
            engaged[target] = there = there + men
            planned[target] = killed = killed + value
            layer = there // size
            share[target] = 0.0 if layer >= len(rates) or killed >= size else rates[layer]
            free[f] -= men
            done = blows.get((f, target), (0, 0.0))
            blows[f, target] = (done[0] + men, done[1] + value)
            return True

        for f in sorted(strikers, key=lambda f: (-self.per_man(f, f.target, f.do), f.id)):
            while f.aimed and free[f] > 0 and strike(f, f.target):
                pass                            # 玩家指定的目標：先盡全力圍攻
            if free[f] <= 0:
                continue
            merit = {t: self.merit(f, t, f.do) for t in self.targets(f, f.do)}
            while free[f] > 0 and merit:        # 其餘的人分散到當下戰果最好的位置
                best, top = None, 0.0
                for t, value in merit.items():
                    value *= share.get(t, t.width[0])
                    if best is None or value > top or (value == top and t.id > best.id):
                        best, top = t, value
                if not strike(f, best):
                    del merit[best]
        return [(f, target, f.do, men, value) for (f, target), (men, value) in blows.items()]

    def play_round(self):
        self.round += 1
        standing = [side for side in self.sides if self.actives[side] and any(self.actives[o] for o in self.hostile[side])]
        answers = self.ask(Lazy(standing, self.state_for))
        orders = {}
        for side in standing:
            answer = answers.get(side)
            if answer is not None and not isinstance(answer, dict):
                self.note(side, f"battle() 必須回傳 dict，收到 {short(answer)}")
            orders[side] = answer if isinstance(answer, dict) else {}
            if orders[side].get("formation") is not None:
                self.change_formation(side, orders[side]["formation"])
        self.challenges(orders)
        self.identify()
        plans = {}
        for side in standing:
            plans.update(self.give_orders(side, orders[side]))
        moves = {}
        for f, (do, target, aimed) in plans.items():
            f.do, f.target, f.aimed = do, target, aimed
            if do == "shift":
                moves[f], f.target, f.aimed = target, None, False

        # 無法出手（接近階段、裝填中、打不到、預備隊）的小隊改記為 wait / reload
        strikers = []
        for f in plans:
            if f.do in IDLE:
                continue
            if f.target is None or not self.can_strike(f):
                if f.do != "guard":
                    f.do = "reload" if f.cooldown > 0 else "wait"
                f.target = None
            else:
                strikers.append(f)
        blows = self.allocate(strikers)
        for f in strikers:                          # 回合末 -1，故 reload=1 不需等待
            f.cooldown = f.kit.reload + (f.do == "volley")
        self.react(blows)
        self.resolve(blows, plans)
        self.recover(plans)
        self.rout(plans)

        # 撤退與換排
        gone = []
        for f in plans:
            if not f.active:
                continue
            if f.do == "retreat":
                gone.append(f)
            elif f.do == "shift":
                f.row = moves[f]
            elif f.do == "flank" and f.row == "rear":       # 繞出去就離開了前排的掩護
                f.row = "wing"
            elif f.do == "guard":
                f.squad.morale = min(f.squad.max_morale, f.squad.morale + TACTICS["guard_morale"])
        self.leave(gone)
        self.refresh()
        self.series.append(self.headcount())
        self.guard.append(self.guarding())

    # ---------------------------------------------------------------- 一騎討
    def challenges(self, orders):
        """battle() 回傳的 "duel"：敵方部隊 id（由我方最勇武的大將出馬），或 {我方部隊 id: 敵方部隊 id}。每位大將每場一次。"""
        led = {side for side in orders if self.generals(side)}          # 回合開始時還有大將的國家
        for side in orders:
            wanted = orders[side].get("duel")
            if not wanted:
                continue
            if not isinstance(wanted, dict):
                if side not in led:
                    self.note(side, "一騎討無效：我方沒有大將在場")
                ready = [a for a in self.generals(side) if a.id not in self.dueled]
                wanted = {max(ready, key=lambda a: (a.leader.valor, a.id)).id: wanted} if ready else {}
            for mine, theirs in list(wanted.items())[:RULES["max_armies"]]:
                if any(one in (mine, theirs) for one in self.dueled):       # 已經交手過，或同一回合剛被對方叫陣
                    continue
                ours = next((a for a in self.generals(side) if a.id == mine), None)
                foe = next((a for other in self.sides if other in self.hostile[side] for a in self.generals(other) if a.id == theirs), None)
                if ours is None or foe is None:
                    self.note(side, f"一騎討無效：{short(mine)} 與 {short(theirs)} 必須都是在場且有大將的敵對部隊")
                else:
                    self.duel(ours, foe, bool(orders.get(foe.side, {}).get("duel")))

    def generals(self, side):
        """還在場、有大將的部隊。"""
        return [a for a in {id(f.army): f.army for f in self.actives[side]}.values() if a.leader]

    def cheer(self, army, amount, other):
        """單挑的結果影響整支部隊的士氣；對方只是小部隊時，依人數比例減少。"""
        men = [sum([f.squad.soldiers for f in self.actives[a.side] if f.army is a]) for a in (army, other)]
        amount *= min(1.0, men[1] / max(1, men[0]))
        for f in self.actives[army.side]:
            if f.army is army:
                f.squad.morale = max(1.0, min(f.squad.max_morale, f.squad.morale + amount))

    def duel(self, ours, foe, willing):
        """叫陣。對方也想單挑、或是比我方勇武時應戰；否則怯戰，士氣下降。敗者的部隊動搖，大將可能陣亡。"""
        rule = RULES["duel"]
        self.dueled.add(ours.id)
        names = [ours.leader.name, foe.leader.name]
        if not (willing or foe.leader.valor > ours.leader.valor or self.rng.random() < rule["accept"]):
            self.cheer(foe, -rule["refuse"], ours)
            self.duels.append([self.round, ours.id, foe.id, *names, "refused", False])
            return
        self.dueled.add(foe.id)
        gap = ours.leader.valor - foe.leader.valor + self.rng.uniform(-rule["luck"], rule["luck"])
        winner, loser = (ours, foe) if gap >= 0 else (foe, ours)
        self.cheer(winner, rule["win"], loser)
        self.cheer(loser, -rule["lose"], winner)
        dead = self.rng.random() < rule["death"]
        winner.leader.learn(rule["exp"])
        if dead:
            loser.leader = None
        self.duels.append([self.round, ours.id, foe.id, *names, "won" if winner is ours else "lost", dead])

    def counter(self, f, foe):
        """f 反擊突擊者 foe 時，每人的期望殺傷。"""
        if f.kit.melee:
            return self.per_man(f, foe, "attack") * TACTICS["counter"]
        spear = copy.copy(f)
        spear.kit, spear.force = f.pike, f.force * f.pike_edge
        spear.condition = self.condition_of(spear)
        return self.per_man(spear, foe, "attack") * TACTICS["counter"] * TACTICS["counter_ranged"]

    def react(self, blows):
        """守方動作對攻方的反制：槍衾反擊突擊、佯退誘敵、火計延燒。會把反擊加進 blows。"""
        upset, charging = {}, {}            # upset：{小隊: 陣腳大亂的人數}
        for _, tgt, do, men, _ in blows:
            if do == "charge":
                charging[tgt] = charging.get(tgt, 0) + men
        for att, tgt, do, men, _ in list(blows):
            size = tgt.squad.soldiers
            if do == "charge" and tgt.do == "guard" and tgt.kit.braced:
                guards = min(size, charging[tgt]) * men / charging[tgt]     # 每人每回合只反擊一次，依人數分給各隊突擊者
                blows.append((tgt, att, "counter", guards, guards * self.counter(tgt, att)))
                upset[att] = upset.get(att, 0) + men
            elif tgt.do == "feint" and att.kit.melee and do in ("attack", "charge", "flank"):
                leader = att.army.leader
                if not (leader and leader.data.get("cunning")):
                    upset[att] = upset.get(att, 0) + men
            elif do == "fire":
                chance = self.fire_chance(att) * min(1.0, men / size / TACTICS["shock_size"]) * (1 - tgt.fireproof)
                if self.rng.random() < chance:
                    tgt.burning = TACTICS["burn_rounds"]
        for att, men in upset.items():              # 撞上槍陣或追擊佯退者的人太多，陣形就散了
            if men >= TACTICS["stumble"] * att.squad.soldiers:
                att.stumbled = True

    def resolve(self, blows, plans):
        """同時結算傷亡、士氣與體力。"""
        losses, shocks = {}, {}
        morale_rate, shock_size, uniform = TACTICS["morale_rate"], TACTICS["shock_size"], self.rng.uniform
        for att, tgt, do, men, value in blows:
            size, fx = tgt.squad.soldiers, (att.pike if do == "counter" else att.kit).fx
            value = min(value * uniform(0.9, 1.1), size)
            att.kills += value
            losses[tgt] = losses.get(tgt, 0) + value
            morale = morale_rate * value / tgt.start * fx.get("morale_damage", 1.0)
            if not tgt.kit.fx.get("fearless"):
                bonus = fx.get("shock", 0) + SHOCKS.get(do, 0)
                if bonus:
                    morale += bonus * min(1.0, men / size / shock_size)
            shocks[tgt] = shocks.get(tgt, 0) + morale
        for f, value in losses.items():
            whole = int(value)
            whole += self.rng.random() < value - whole
            f.squad.soldiers = max(0, f.squad.soldiers - whole)
        hot = 1.0 if self.site.temperature <= RULES["heat"]["above"] else RULES["heat"]["stamina"]
        for f in plans:
            if f.burning:
                f.burning -= 1
                f.squad.lose(TACTICS["burn_loss"])
                shocks[f] = shocks.get(f, 0) + TACTICS["burn_morale"]
            spent = STAMINA[f.do] * f.kit.tiring * FORMATIONS[f.army.formation]["effects"].get("tiring", 1)
            f.stamina = max(0.0, f.stamina - spent * (hot if f.kit.weight >= 3 else 1.0))
        for f, value in shocks.items():
            f.squad.morale -= value * self.auras[id(f.army)]

    def recover(self, plans):
        """記錄動作，處理鼓舞、預備隊休息，並換上下一回合的狀態。"""
        for f in plans:
            f.last = f.do
            f.trace += CODES[f.do]
            f.charged = f.charged or f.do == "charge"
            f.cooldown = max(0, f.cooldown - 1)
            f.disordered, f.stumbled, f.exposed = f.stumbled, False, self.fog(f, self.round + 1)
        cheers = {}
        for f in plans:
            if f.do == "rally" and f.squad.soldiers > 0:
                cheers.setdefault(id(f.army), []).append(f)
        for criers in cheers.values():          # 同一支部隊的鼓舞合併計算，分成幾隊來喊都一樣
            mates = [x for x in self.actives[criers[0].side] if x.army is criers[0].army and x.squad.morale > 0]
            men = sum([f.squad.soldiers for f in criers])
            voice = sum([f.squad.soldiers * (TACTICS["rally"] + f.kit.fx.get("rally", 0)) for f in criers]) / men
            gain = voice * min(1.0, 4 * men / max(1, sum([x.squad.soldiers for x in mates])))
            for mate in mates:
                mate.squad.morale = min(mate.squad.max_morale, mate.squad.morale + gain)
                mate.disordered = False
        for f in plans:
            if f.resting and f.do not in ("shift", "rally") and f.squad.morale > 0:
                f.stamina = min(FULL_STAMINA, f.stamina + TACTICS["reserve_rest"])
                f.squad.morale = min(f.squad.max_morale, f.squad.morale + TACTICS["reserve_morale"])
        for f in plans:
            f.settle()

    def leave(self, gone):
        """奉命撤退：撤退的小隊士氣下降，留下來的友軍也會動搖。"""
        for f in gone:
            f.status, f.left = "withdrawn", self.round
            f.squad.morale = max(1.0, f.squad.morale - TACTICS["retreat_morale"] * self.auras[id(f.army)])
        for f in gone:
            for ally in self.fighters[f.side]:
                if ally.active and not ally.vowed and not ally.squad.flag("fearless"):
                    shock = TACTICS["retreat_shock"] * f.start / self.start[f.side]
                    ally.squad.morale = max(1.0, ally.squad.morale - shock * self.auras[id(ally.army)])

    def rout(self, plans):
        """潰逃與其連帶影響（同回合只連鎖一次）。"""
        for f in plans:
            if f.vowed and f.squad.soldiers > 0:
                f.squad.morale = max(1.0, f.squad.morale)
        routed = [f for f in plans if f.squad.soldiers <= 0 or f.squad.morale <= 0]
        for f in routed:
            f.status, f.left = "routed", self.round
        for f in routed:
            for ally in self.fighters[f.side]:
                if ally.active and not ally.vowed and not ally.squad.flag("fearless"):
                    ally.squad.morale -= TACTICS["rout_shock"] * f.start / self.start[f.side] * self.auras[id(ally.army)]
        for f in plans if routed else ():
            if f.active and f.squad.morale <= 0:
                f.status, f.left = "routed", self.round

    # ---------------------------------------------------------------- 收尾
    def chase(self, side, runners):
        """追兵對 side 敗兵（runners）的壓力：人數比 × 體力 × 速度平方，並計入地形、天候與側翼包抄。

        除以各小隊自己的速度平方後，就是該小隊承受的追擊強度。
        """
        hunters = [f for foe in self.sides if foe in self.hostile[side] for f in self.actives[foe]]
        press = sum([f.squad.soldiers * f.squad.fx.get("hunter", 1) * f.kit.speed ** 2 * (0.5 + 0.5 * f.stamina / FULL_STAMINA)
                     for f in hunters])
        press /= max(1, sum([f.squad.soldiers for f in runners]))
        wing = sum([f.squad.soldiers for f in hunters if f.row == "wing"]) / max(1, sum([f.squad.soldiers for f in hunters]))
        wing = 1 + (TACTICS["pursuit_wing"] - 1) * min(1.0, wing / RULES["aura_share"])
        ground = wing * TERRAIN[self.site.terrain]["pursuit"] * WEATHER[self.site.weather]["pursuit"] * self.trap.get(side, 1.0)
        return press, ground * (RULES["night"]["pursuit"] if self.site.night else 1.0) * (1 + self.bonuses.get(side, {}).get("retreat", 0))

    def pursued(self, f, press, ground, status, head=1.0):
        """這支小隊被追擊的損失比例。"""
        if f.vowed:
            return TACTICS["stand_doom"]
        effects, leader = FORMATIONS[f.army.formation]["effects"], f.army.leader
        ground *= max(0.3, 1 - leader.trait("cover")) if leader else 1.0
        rate = TACTICS["pursuit_" + status] * min(TACTICS["pursuit_max"], press / f.kit.speed ** 2) * ground * head
        rate *= f.squad.fx.get("pursuit_taken", 1.0) * (2 if effects.get("no_retreat") else 1)
        return min(TACTICS["pursuit_cap"], rate)

    def rearguard(self, side):
        """殿軍的掩護：{離開戰場的回合: 追擊損失的倍率}。之後每回合只要還有夠多的友軍撐著，追兵就被拖住。"""
        foes, cover, shield = self.hostile[side], {}, 1.0
        for turn in range(self.round, 0, -1):
            cover[turn] = shield
            holding = self.guard[turn - 1][side]            # 該回合開始時還在場的人數
            against = sum([self.series[turn - 1][foe] for foe in foes])
            shield *= 1 - (1 - TACTICS["pursuit_head"]) * min(1.0, holding / max(1, TACTICS["rearguard"] * against))
        return cover

    def finish(self):
        """結算追擊、傷兵歸隊與士氣。results：win / lose / draw（回合用盡）/ collapse（同歸於盡）。"""
        standing = {side for side in self.sides if self.actives[side]}
        leaving = {side for side in standing if self.series[-1][side] < sum(
            [f.squad.soldiers for f in self.fighters[side] if f.status == "withdrawn"])}
        for side in [s for s in leaving if self.hostile[s] & standing - leaving]:       # 主力已經離開，剩下的殿軍也跟著走
            standing.discard(side)
            for f in self.actives[side]:
                f.status, f.left = "withdrawn", self.round
        results = {}
        for side in self.sides:
            rivals = self.hostile[side] & standing
            if side in standing:
                results[side] = "draw" if rivals else "win"
            else:       # 自己潰散但盟友擊退了共同的敵人，仍算獲勝
                results[side] = "lose" if rivals else "win" if standing else "collapse"

        summary = {}
        for side in self.sides:
            beaten = results[side] == "lose"
            if beaten:
                press, ground = self.chase(side, self.fighters[side])
                cover = self.rearguard(side)
            care, roster = self.bonuses.get(side, {}).get("wounded", 0), []
            for f in self.fighters[side]:
                s, army = f.squad, f.army
                casualties = f.start - s.soldiers
                if beaten and s.soldiers > 0:
                    f.hunted = round(s.soldiers * self.pursued(f, press, ground, f.status, cover[f.left]))
                    s.soldiers -= f.hunted
                healed = RULES["wounded_return"][results[side]] + s.fx.get("wounded", 0) + care + (army.leader.trait("wounded") if army.leader else 0)
                s.soldiers += int(casualties * min(0.9, healed))
                army.record["kills"] += round(f.kills)
                army.record["lost"] += f.start - s.soldiers
                roster.append([f.id, s.unit, s.weapon, s.armor, s.gear, f.row, f.start, s.soldiers,
                               round(max(0.0, s.morale)), f.status, round(f.kills), round(s.training), round(f.stamina), f.trace, f.hunted])
                if f.status == "routed":
                    s.morale = max(s.morale, s.max_morale * TACTICS["rout_morale"])
                elif results[side] == "win":
                    s.morale = min(s.max_morale, s.morale + TACTICS["victory_morale"])
                s.morale = max(s.morale, 1.0)
            summary[side] = {"result": results[side], "before": self.start[side],
                             "after": sum(f.squad.soldiers for f in self.fighters[side]),
                             "kills": round(sum(f.kills for f in self.fighters[side])),
                             "hunted": sum(f.hunted for f in self.fighters[side]),
                             "power": self.power[side], "roster": roster}
            men = sum(s.soldiers for _, s in self.spare[side])
            if men:
                row = summary[side]
                row["spare"] = self.scatter(side, row["before"], row["after"]) if beaten else (men, men)
        return {"sides": summary, "rounds": self.round,
                "hostile": [[a, b] for i, a in enumerate(self.sides) for b in self.sides[i + 1:] if b in self.hostile[a]],
                "duels": self.duels, "night": self.site.night,
                "series": {side: [n[side] for n in self.series] for side in self.sides}}
