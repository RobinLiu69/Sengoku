"""會戰模擬：多國部隊在同一座城內逐回合交戰，各國每回合同時下令、同時結算。

所有規則只看「人數比例」，不看絕對人數：一萬人打一萬人與一百人打一百人，過程相同；
把一支大隊拆成許多小隊（或反過來）不會得到額外好處。
"""
from __future__ import annotations

from collections.abc import Mapping

from .catalog import ACTIONS, FORMATIONS, RULES, TACTICS, TERRAIN, WEATHER
from .model import RuleError, short


RATES = {}              # {（天候, 地形）: {（攻方條件, 守方條件, 動作, 守方動作）: per_man 中與會戰無關的部分}}，所有會戰共用
CONDITIONS = {}         # 戰鬥條件（裝備、陣形、是否在後排、是否突擊過）的編號
MAX_RATES = 200000      # 快取筆數上限，超過就清空重來


def crowd(extra, size):
    """目標有 size 人時，extra 人圍攻相當於多少「全效率」的人。"""
    total, low = 0.0, 0
    for rate in RULES["crowding"]:
        if extra <= low:
            break
        total += rate * (min(extra, low + size) - low)
        low += size
    return total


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

    def __init__(self, squad, army):
        self.squad = squad
        self.army = army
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
        self.kit = (squad.kit, army.formation)
        self.shelter = 1.0          # 城牆讓守城方少受的傷害
        self.dug_in = 1.0 if army.moved else RULES["dug_in"]
        self.hidden = False         # 在後排且受前排掩護；由 Battle.refresh() 更新
        self.condition = 0          # 目前戰鬥條件的編號；由 Battle.refresh() 更新

    @property
    def active(self):
        return self.status == "active"


class Battle:
    def __init__(self, city, armies, hostile, weather, rng, ask, note):
        """armies: {國家 id: [Army]}；hostile: {國家 id: 敵對國家 id 的集合}
        ask（{國家: state}） 取得各國命令，state 在查詢時才計算；note（國家, text） 回報錯誤。
        """
        self.city = city
        self.sides = list(armies)
        self.hostile = hostile
        self.weather = weather
        self.rng = rng
        self.ask = ask
        self.note = note
        self.round = 0
        self.rates = RATES.setdefault((weather, city.terrain), {})
        self.fighters = {side: [Fighter(s, a) for a in armies[side] for s in a.squads] for side in self.sides}
        self.everyone = [f for side in self.sides for f in self.fighters[side]]
        for f in self.fighters.get(city.owner, ()):
            f.shelter = 1 - RULES["wall_bonus"] * city.defense / city.max_defense
        self.start = {side: sum(f.start for f in self.fighters[side]) for side in self.sides}
        self.auras = {id(a): a.aura("army_morale", 1.0) for side in self.sides for a in armies[side]}
        self.power = {side: round(sum(f.squad.power for f in self.fighters[side])) for side in self.sides}
        self.refresh()
        self.series = [self.headcount()]

    # ---------------------------------------------------------------- 狀態查詢
    def refresh(self):
        """重算各方在場小隊、後排是否受到前排掩護，以及每支小隊能打的敵人。"""
        self.actives = {}
        self.exposed = {}           # 沒有前排掩護、人人都打得到的小隊
        for side in self.sides:
            squads = self.actives[side] = [f for f in self.fighters[side] if f.status == "active"]
            front = rear = 0
            for f in squads:
                if f.row == "front":
                    front += f.squad.soldiers
                else:
                    rear += f.squad.soldiers
            covered = front > 0 and front * RULES["screen"] >= rear
            for f in squads:
                f.hidden = covered and f.row == "rear"
                key = (f.kit, f.hidden, f.charged)
                f.condition = CONDITIONS.get(key) or CONDITIONS.setdefault(key, len(CONDITIONS) + 1)
            self.exposed[side] = [f for f in squads if not f.hidden]
        self.foes, self.front_foes = {}, {}
        for side in self.sides:
            rivals = [foe for foe in self.sides if foe in self.hostile[side]]
            self.foes[side] = [f for foe in rivals for f in self.actives[foe]]
            self.front_foes[side] = [f for foe in rivals for f in self.exposed[foe]]
        self.views = {}             # 本回合已算好的小隊資料與戰力

    def headcount(self):
        return {side: sum([f.squad.soldiers for f in self.actives[side]]) for side in self.sides}

    def can_strike(self, f):
        """這回合是否能出手（第 1 回合為接近階段；鐵砲需裝填）。"""
        if f.cooldown > 0:
            return False
        return self.round > 1 or not f.squad.melee or f.squad.mounted or f.squad.infiltrator

    def targets(self, att, do):
        """打得到的敵人；前排全滅或人數太少時，後排視同前排。"""
        if do == "flank":
            return self.foes[att.side]
        if att.hidden and not att.squad.w["rear_power"]:
            return []
        return self.foes[att.side] if att.squad.w["vs_rear"] > 0 else self.front_foes[att.side]

    # ---------------------------------------------------------------- 傷害公式
    def per_man(self, att, tgt, do, estimate=False):
        """每名攻擊者的期望殺傷。estimate=True 時不洩漏敵方本回合命令。"""
        theirs = None if estimate else tgt.do
        blocked = do == "flank" and not estimate and tgt.hidden and self.screened(tgt.side)
        key = (att.condition, tgt.condition, do, theirs, blocked)
        rate = self.rates.get(key)
        if rate is None:
            if len(self.rates) >= MAX_RATES:
                self.rates.clear()
            rate = self.rates[key] = self.base_rate(att, tgt, do, theirs, blocked)
        return rate[0] * (rate[1] * tgt.shelter * tgt.dug_in)

    def base_rate(self, att, tgt, do, theirs, blocked):
        """與城防、有無移動無關的傷害，回傳（基礎值, 倍率）；theirs 是守方本回合動作，未知則為 None。

        結果會依 per_man() 的 key 快取：這裡若用到新的條件，key 也要跟著加。
        """
        s, t = att.squad, tgt.squad
        ranged, cls = not s.melee, s.w["class"]
        m = 1.0
        if do != "flank":
            if att.hidden:
                m *= s.w["rear_power"]
            if tgt.hidden:
                m *= s.w["vs_rear"]
        m *= s.mul("dealt")
        m *= s.mul("vs_mounted") if t.mounted else s.mul("vs_foot")

        ours = FORMATIONS[att.army.formation]["effects"]
        foes = FORMATIONS[tgt.army.formation]["effects"]
        m *= ours.get("dealt", 1) * foes.get("taken", 1)
        m *= ours.get("ranged_dealt" if ranged else "melee_dealt", 1)
        if not ranged:
            m *= foes.get("melee_taken", 1)

        guarding = theirs == "guard"
        if do == "charge" and not (guarding and self.braced(t)):
            if att.charged:
                m *= TACTICS["recharge"]
            else:
                m *= TACTICS["charge"] * s.mul("charge") * ours.get("charge_dealt", 1)
        elif do == "flank":
            m *= TACTICS["flank"] * s.mul("flank") * ours.get("flank_dealt", 1) * foes.get("flank_taken", 1)
            if blocked:
                m *= TACTICS["flank_blocked"]
        elif do == "guard":
            m *= TACTICS["guard"]

        if guarding:
            m *= TACTICS["guard_ranged_taken" if ranged else "guard_melee_taken"]
        elif theirs == "charge":
            m *= TACTICS["charge_taken"]
        elif theirs in ("shift", "retreat"):
            m *= TACTICS["exposed_taken"]

        m *= t.mul("ranged_taken" if ranged else "melee_taken")
        m *= t.mul(cls + "_taken") if cls in ("bow", "gun", "polearm") else 1.0
        m *= self.environment(s, do)
        return TACTICS["kill_rate"] * s.attack / t.kit.defense(ranged, s.w["pierce"]), m

    def expected(self, att, tgt, do, estimate=False):
        """只有這支小隊打這個目標時的期望殺傷人數。"""
        size = tgt.squad.soldiers
        return min(size, crowd(att.squad.soldiers, size) * self.per_man(att, tgt, do, estimate))

    @staticmethod
    def braced(squad):
        return squad.w["class"] == "polearm" or squad.flag("barricade")

    def screened(self, side):
        return any([f.do == "guard" for f in self.exposed[side]])

    def environment(self, squad, do):
        weather, terrain = WEATHER[self.weather]["mods"], TERRAIN[self.city.terrain]["mods"]
        if self.weather == "rain" and squad.flag("no_rain"):
            weather = {}
        m = 1.0
        for mods in (weather, terrain):
            if mods:
                m *= mods.get(squad.w["class"], 1) * mods.get(do, 1)
                if squad.mounted:
                    m *= mods.get("mounted", 1)
        return m

    # ---------------------------------------------------------------- 命令
    def state_for(self, side):
        def common(f):
            """敵我雙方都看得到的欄位，以及未四捨五入的戰力；同一回合只算一次。"""
            if f not in self.views:
                view = f.squad.view()
                view.update(army=f.army.id, formation=f.army.formation, row=f.row, start_soldiers=f.start,
                            last_order=f.last)
                self.views[f] = view, f.squad.power
            return self.views[f]

        def own(f):
            targets = self.targets(f, "attack") if self.can_strike(f) else ()
            return {**common(f)[0], "reload_left": f.cooldown, "charged": f.charged,
                    "targets": {t.id: round(self.expected(f, t, "attack", True), 1) for t in targets}}

        mine, theirs = self.actives[side], self.foes[side]
        return {
            "round": self.round, "max_rounds": RULES["battle_rounds"],
            "city": self.city.id, "terrain": self.city.terrain, "weather": self.weather,
            "defending": self.city.owner == side,
            "my_power": round(sum([common(f)[1] for f in mine]), 1),
            "enemy_power": round(sum([common(f)[1] for f in theirs]), 1),
            "my_squads": [own(f) for f in mine],
            "enemy_squads": [{**common(f)[0], "faction": f.side} for f in theirs],
        }

    def give_orders(self, side, orders):
        """套用玩家命令；沒有命令或命令無效的小隊改用預設戰術。"""
        if not isinstance(orders, dict):
            if orders is not None:
                self.note(side, f"battle() 必須回傳 dict，收到 {short(orders)}")
            orders = {}
        known = {f.id for f in self.fighters[side]} | {"all"}
        for key in orders:
            if key not in known:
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
        if isinstance(order, str):
            order = {"do": order}
        if not isinstance(order, dict):
            raise RuleError(f"命令必須是 dict，收到 {short(order)}")
        do = order.get("do", "attack")
        if not isinstance(do, str) or do not in ACTIONS:
            raise RuleError(f"動作 {short(do)} 不存在，可用：{', '.join(ACTIONS)}")
        if do == "charge" and not f.squad.melee:
            raise RuleError("charge 需要近戰武器")
        if do == "flank" and not (f.squad.mounted or f.squad.infiltrator):
            raise RuleError("flank 限騎乘兵種與忍者")
        if do in ("shift", "retreat"):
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
            score *= 0.6 if self.braced(t.squad) else 0.9
        return score

    def worth(self, f, t, do):
        return crowd(f.squad.soldiers, t.squad.soldiers) * self.merit(f, t, do)

    def default_order(self, f):
        """預設戰術：挑期望戰果最高的攻擊；後排近戰兵在前排薄弱時遞補。"""
        s = f.squad
        if f.hidden and not s.w["rear_power"] and not (s.mounted or s.infiltrator):
            squads = self.actives[f.side]
            thin = 2 * sum(x.squad.soldiers for x in squads if x.row == "front") < sum(x.squad.soldiers for x in squads)
            return ("shift" if self.round > 1 and thin else "guard"), None, False
        if self.round == 1 and not self.can_strike(f):
            return "guard", None, False         # 接近階段還打不到人，先穩住陣腳
        actions = ["attack"]
        if s.melee and not f.charged and not f.hidden:
            actions.append("charge")
        if s.mounted or s.infiltrator:
            actions.append("flank")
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
        """分配人力：每個目標最多容納其人數 3 倍的攻擊者，圍攻的人越多效率越低。

        沒有指定目標的小隊會自行分散到戰果最好的位置，所以把大隊拆成小隊不會占到便宜。

        回傳 [（攻擊者, 目標, 動作, 投入人數, 期望殺傷）]。
        """
        rates = RULES["crowding"]
        engaged, planned, blows = {}, {}, {}
        share = {}                              # 目標目前輪到第幾倍的攻擊者、效率剩多少；沒列出的是還沒人打
        free = {f: f.squad.soldiers for f in strikers}

        def strike(f, target):
            size, there, killed = target.squad.soldiers, engaged.get(target, 0), planned.get(target, 0.0)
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
                    value *= share.get(t, rates[0])
                    if best is None or value > top or (value == top and t.id > best.id):
                        best, top = t, value
                if not strike(f, best):
                    del merit[best]
        return [(f, target, f.do, men, value) for (f, target), (men, value) in blows.items()]

    def play_round(self):
        self.round += 1
        standing = [side for side in self.sides if self.actives[side] and self.foes[side]]
        answers = self.ask(Lazy(standing, self.state_for))
        plans = {}
        for side in standing:
            plans.update(self.give_orders(side, answers.get(side)))
        for f, (do, target, aimed) in plans.items():
            f.do, f.target, f.aimed = do, target, aimed

        # 無法出手（接近階段、裝填中、打不到）的小隊改記為 wait / reload
        strikers = []
        for f in plans:
            if f.do in ("shift", "retreat"):
                continue
            if f.target is None or not self.can_strike(f):
                if f.do != "guard":
                    f.do = "reload" if f.cooldown > 0 else "wait"
                f.target = None
            else:
                strikers.append(f)
        blows = self.allocate(strikers)
        for f in strikers:
            f.cooldown = f.squad.reload             # 回合末 -1，故 reload=1 不需等待
        # 突擊撞上持長柄堅守的敵人：立刻遭到反擊
        for att, tgt, do, men, _ in list(blows):
            if do == "charge" and tgt.do == "guard" and self.braced(tgt.squad):
                guards = min(tgt.squad.soldiers, men)
                rate = self.per_man(tgt, att, "attack") * TACTICS["counter"] * (1 if tgt.squad.melee else 0.5)
                blows.append((tgt, att, "counter", guards, guards * rate))

        # 同時結算傷亡與士氣
        losses, shocks = {}, {}
        surprise = {"charge": TACTICS["charge_shock"], "flank": TACTICS["flank_shock"]}
        morale_rate, shock_size, uniform = TACTICS["morale_rate"], TACTICS["shock_size"], self.rng.uniform
        for att, tgt, do, men, value in blows:
            size, fx = tgt.squad.soldiers, att.squad.fx
            value = min(value * uniform(0.9, 1.1), size)
            att.kills += value
            losses[tgt] = losses.get(tgt, 0) + value
            morale = morale_rate * value / tgt.start * fx.get("morale_damage", 1.0)
            if not tgt.squad.fx.get("fearless"):
                bonus = fx.get("shock", 0) + surprise.get(do, 0)
                if bonus:
                    morale += bonus * min(1.0, men / size / shock_size)
            shocks[tgt] = shocks.get(tgt, 0) + morale
        for f, value in losses.items():
            whole = int(value)
            whole += self.rng.random() < value - whole
            f.squad.soldiers = max(0, f.squad.soldiers - whole)
        for f, value in shocks.items():
            f.squad.morale -= value * self.auras[id(f.army)]
        for f in plans:
            f.last = f.do
            if f.do == "charge":
                f.charged = True
            if f.cooldown > 0:
                f.cooldown -= 1

        # 潰逃與其連帶影響（同回合只連鎖一次）
        routed = [f for f in plans if f.squad.soldiers <= 0 or f.squad.morale <= 0]
        for f in routed:
            f.status = "routed"
        for f in routed:
            for ally in self.fighters[f.side]:
                if ally.active and not ally.squad.flag("fearless"):
                    ally.squad.morale -= (TACTICS["rout_shock"] * f.start / self.start[f.side]
                                          * self.auras[id(ally.army)])
        for f in plans if routed else ():
            if f.active and f.squad.morale <= 0:
                f.status = "routed"

        # 撤退與換排
        for f in plans:
            if not f.active:
                continue
            if f.do == "retreat":
                f.status = "withdrawn"
            elif f.do == "shift":
                f.row = "rear" if f.row == "front" else "front"
            elif f.do == "guard":
                f.squad.morale = min(f.squad.max_morale, f.squad.morale + TACTICS["guard_morale"])
        self.refresh()
        self.series.append(self.headcount())

    # ---------------------------------------------------------------- 收尾
    def finish(self):
        """結算追擊、傷兵歸隊與士氣。results：win / lose / draw（回合用盡）/ collapse（同歸於盡）。"""
        standing = {side for side in self.sides if self.actives[side]}
        results = {}
        for side in self.sides:
            rivals = self.hostile[side] & standing
            if side in standing:
                results[side] = "draw" if rivals else "win"
            else:       # 自己潰散但盟友擊退了共同的敵人，仍算獲勝
                results[side] = "lose" if rivals else "win" if standing else "collapse"

        summary = {}
        for side in self.sides:
            chasers = [f for foe in self.hostile[side] & standing for f in self.actives[foe]]
            mounted = any(f.squad.mounted for f in chasers)
            roster = []
            for f in self.fighters[side]:
                s = f.squad
                casualties = f.start - s.soldiers
                if results[side] == "lose" and chasers and s.soldiers > 0:
                    rate = TACTICS["pursuit_routed" if f.status == "routed" else "pursuit_withdrawn"]
                    rate *= s.mul("pursuit_taken") * (TACTICS["pursuit_mounted"] if mounted else 1.0)
                    s.soldiers -= int(round(s.soldiers * rate))
                s.soldiers += int(casualties * min(0.9, RULES["wounded_return"] + s.fx.get("wounded", 0)))
                roster.append([f.id, s.unit, s.weapon, s.armor, s.gear, f.row, f.start, s.soldiers,
                               round(max(0.0, s.morale)), f.status, round(f.kills)])
                if f.status == "routed":
                    s.morale = max(s.morale, s.max_morale * TACTICS["rout_morale"])
                elif results[side] == "win":
                    s.morale = min(s.max_morale, s.morale + TACTICS["victory_morale"])
                s.morale = max(s.morale, 1.0)
            summary[side] = {"result": results[side], "before": self.start[side],
                             "after": sum(f.squad.soldiers for f in self.fighters[side]),
                             "kills": round(sum(f.kills for f in self.fighters[side])),
                             "power": self.power[side], "roster": roster}
        return {"sides": summary, "rounds": self.round,
                "hostile": [[a, b] for i, a in enumerate(self.sides) for b in self.sides[i + 1:] if b in self.hostile[a]],
                "series": {side: [n[side] for n in self.series] for side in self.sides}}
