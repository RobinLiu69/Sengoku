"""會戰模擬：兩軍在同一座城內逐回合交戰，雙方每回合同時下令、同時結算。"""
from __future__ import annotations

from .catalog import ACTIONS, FORMATIONS, RULES, TACTICS, TERRAIN, WEATHER
from .model import RuleError, short

SIDES = ("west", "east")


def other(side):
    return "east" if side == "west" else "west"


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
        self.target = None
        self.killed = 0

    @property
    def active(self):
        return self.status == "active"


class Battle:
    def __init__(self, city, armies, weather, rng, ask, note):
        """armies: {side: [Army]};ask(side, state) 取得玩家命令；note(side, text) 回報錯誤。"""
        self.city = city
        self.armies = armies
        self.weather = weather
        self.rng = rng
        self.ask = ask
        self.note = note
        self.round = 0
        self.fighters = {side: [Fighter(s, a) for a in armies[side] for s in a.squads] for side in SIDES}
        self.auras = {id(a): a.best("army_morale", 1.0, min) for side in SIDES for a in armies[side]}
        for side in SIDES:
            self.trim_front(side)
        self.log = [self.snapshot()]

    # ---------------------------------------------------------------- 狀態查詢
    def active(self, side):
        return [f for f in self.fighters[side] if f.active]

    def has_front(self, side):
        return any(f.row == "front" for f in self.active(side))

    def in_rear(self, fighter):
        """前排全空時，後排視同前排。"""
        return fighter.row == "rear" and self.has_front(fighter.side)

    def trim_front(self, side):
        front = [f for f in self.fighters[side] if f.row == "front"]
        for f in front[RULES["front_limit"]:]:
            f.row = "rear"

    def can_strike(self, f):
        """這回合是否能出手（第 1 回合為接近階段；鐵砲需裝填）。"""
        if f.cooldown > 0:
            return False
        return self.round > 1 or not f.squad.melee or f.squad.mounted or f.squad.infiltrator

    def reachable(self, att, tgt, do):
        if do == "flank":
            return True
        if self.in_rear(att) and not att.squad.w["rear_power"]:
            return False
        return not self.in_rear(tgt) or att.squad.w["vs_rear"] > 0

    def targets(self, att, do):
        return [t for t in self.active(other(att.side)) if self.reachable(att, t, do)]

    # ---------------------------------------------------------------- 傷害公式
    def expected(self, att, tgt, do, estimate=False):
        """期望殺傷人數（未含亂數與集火遞減）。estimate=True 時不洩漏敵方本回合命令。"""
        s, t = att.squad, tgt.squad
        ranged, cls = not s.melee, s.w["class"]
        m = 1.0
        if do != "flank":
            if self.in_rear(att):
                m *= s.w["rear_power"]
            if self.in_rear(tgt):
                m *= s.w["vs_rear"]
        m *= s.mul("dealt")
        m *= s.mul("vs_mounted") if t.mounted else s.mul("vs_foot")

        mine = FORMATIONS[att.army.formation]["effects"]
        theirs = FORMATIONS[tgt.army.formation]["effects"]
        m *= mine.get("dealt", 1) * theirs.get("taken", 1)
        m *= mine.get("ranged_dealt" if ranged else "melee_dealt", 1)
        if not ranged:
            m *= theirs.get("melee_taken", 1)

        guarding = not estimate and tgt.do == "guard"
        if do == "charge" and not (guarding and self.braced(t)):
            if att.charged:
                m *= TACTICS["recharge"]
            else:
                m *= TACTICS["charge"] * s.mul("charge") * mine.get("charge_dealt", 1)
        elif do == "flank":
            m *= TACTICS["flank"] * s.mul("flank") * mine.get("flank_dealt", 1) * theirs.get("flank_taken", 1)
            if not estimate and self.in_rear(tgt) and self.screened(tgt.side):
                m *= TACTICS["flank_blocked"]
        elif do == "guard":
            m *= TACTICS["guard"]

        if guarding:
            m *= TACTICS["guard_ranged_taken" if ranged else "guard_melee_taken"]
        elif not estimate and tgt.do == "charge":
            m *= TACTICS["charge_taken"]
        elif not estimate and tgt.do in ("shift", "retreat"):
            m *= TACTICS["exposed_taken"]

        m *= t.mul("ranged_taken" if ranged else "melee_taken")
        m *= t.mul(cls + "_taken") if cls in ("bow", "gun", "polearm") else 1.0
        m *= self.environment(s, do)
        if self.city.owner == tgt.side:
            m *= 1 - RULES["wall_bonus"] * self.city.defense / self.city.max_defense
        if not tgt.army.moved:
            m *= RULES["dug_in"]
        return s.soldiers * TACTICS["kill_rate"] * s.attack / t.defense(ranged, s.w["pierce"]) * m

    @staticmethod
    def braced(squad):
        return squad.w["class"] == "polearm" or squad.flag("barricade")

    def screened(self, side):
        return any(f.do == "guard" and not self.in_rear(f) for f in self.active(side))

    def environment(self, squad, do):
        weather, terrain = WEATHER[self.weather]["mods"], TERRAIN[self.city.terrain]["mods"]
        if self.weather == "rain" and squad.flag("no_rain"):
            weather = {}
        m = 1.0
        for mods in (weather, terrain):
            m *= mods.get(squad.w["class"], 1)
            m *= mods.get(do, 1)
            if squad.mounted:
                m *= mods.get("mounted", 1)
        return m

    # ---------------------------------------------------------------- 命令
    def state_for(self, side):
        foe = other(side)

        def show(f, mine):
            view = f.squad.view()
            view.update(army=f.army.id, formation=f.army.formation, row=f.row, start_soldiers=f.start,
                        last_order=f.do if self.round > 1 else None)
            if mine:
                view["reload_left"] = f.cooldown
                view["charged"] = f.charged
                view["targets"] = {t.id: round(min(t.squad.soldiers, self.expected(f, t, "attack", True)), 1)
                                   for t in self.targets(f, "attack")} if self.can_strike(f) else {}
            return view

        mine, theirs = self.active(side), self.active(foe)
        return {
            "round": self.round, "max_rounds": RULES["battle_rounds"], "front_limit": RULES["front_limit"],
            "city": self.city.id, "terrain": self.city.terrain, "weather": self.weather,
            "defending": self.city.owner == side,
            "my_power": round(sum(f.squad.power for f in mine), 1),
            "enemy_power": round(sum(f.squad.power for f in theirs), 1),
            "my_squads": [show(f, True) for f in mine],
            "enemy_squads": [show(f, False) for f in theirs],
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
        for f in self.active(side):
            order = orders.get(f.id, orders.get("all"))
            try:
                plan[f] = self.parse_order(f, order) if order is not None else self.default_order(f)
            except RuleError as err:
                self.note(side, f"會戰第 {self.round} 回合 {f.id}:{err}；改用預設戰術")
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
            return do, None
        options = self.targets(f, do)
        target = order.get("target")
        if target is not None:
            foe = [t for t in self.fighters[other(f.side)] if t.id == target]
            if not foe:
                raise RuleError(f"目標 {short(target)} 不存在")
            if foe[0] in options:
                return do, foe[0]
            # 目標已潰逃或打不到：自動改打最佳目標
        return do, self.best_target(f, do, options)

    def best_target(self, f, do, options):
        if not options:
            return None
        return max(options, key=lambda t: self.worth(f, t, do))

    def worth(self, f, t, do):
        kills = min(t.squad.soldiers, self.expected(f, t, do, True))
        score = kills * t.squad.price
        if do == "charge":
            score *= 0.6 if self.braced(t.squad) else 0.9
        return score

    def default_order(self, f):
        """預設戰術：挑期望戰果最高的攻擊；後排近戰兵在前排有空位時遞補。"""
        s = f.squad
        if self.in_rear(f) and not s.w["rear_power"] and not (s.mounted or s.infiltrator):
            front = sum(1 for x in self.active(f.side) if x.row == "front")
            return ("shift", None) if self.round > 1 and front < min(3, RULES["front_limit"]) else ("guard", None)
        if self.round == 1 and not self.can_strike(f):
            return "guard", None        # 接近階段還打不到人，先穩住陣腳
        actions = ["attack"]
        if s.melee and not f.charged and not self.in_rear(f):
            actions.append("charge")
        if s.mounted or s.infiltrator:
            actions.append("flank")
        best = None
        for do in actions:
            target = self.best_target(f, do, self.targets(f, do))
            if target is not None:
                score = self.worth(f, target, do)
                if best is None or score > best[0]:
                    best = (score, do, target)
        return (best[1], best[2]) if best else ("guard", None)

    # ---------------------------------------------------------------- 主流程
    def run(self):
        while self.round < RULES["battle_rounds"] and self.active("west") and self.active("east"):
            self.play_round()
        return self.finish()

    def play_round(self):
        self.round += 1
        states = {side: self.state_for(side) for side in SIDES}
        answers = {side: self.ask(side, states[side]) for side in SIDES}
        plans = {}
        for side in SIDES:
            plans.update(self.give_orders(side, answers[side]))
        everyone = list(plans)
        for f, (do, target) in plans.items():
            f.do, f.target, f.killed = do, target, 0

        # 收集攻擊。無法出手（接近階段、裝填中、打不到）的小隊改記為 wait
        hits = []
        for f in everyone:
            if f.do in ("shift", "retreat"):
                continue
            if f.target is None or not self.can_strike(f):
                if f.do != "guard":
                    f.do = "reload" if f.cooldown > 0 else "wait"
                f.target = None
        for f in everyone:
            if f.target is not None:
                hits.append([f, f.target, f.do, self.expected(f, f.target, f.do)])
                f.cooldown = f.squad.reload      # 回合末 -1，故 reload=1 不需等待
                # 突擊撞上持長柄堅守的敵人：立刻遭到反擊
                if f.do == "charge" and f.target.do == "guard" and self.braced(f.target.squad):
                    hits.append([f.target, f, "counter", self.counter_damage(f.target, f)])

        # 集火遞減：打同一目標時，期望傷害高者優先
        by_target = {}
        for hit in hits:
            by_target.setdefault(hit[1], []).append(hit)
        steps = RULES["crowding"]
        damage = []
        for target, group in by_target.items():
            group.sort(key=lambda h: (-h[3], h[0].id))
            for index, (att, tgt, do, value) in enumerate(group):
                value *= steps[min(index, len(steps) - 1)] * self.rng.uniform(0.9, 1.1)
                damage.append((att, tgt, do, value))

        # 同時結算傷亡與士氣
        losses, shocks = {}, {}
        for att, tgt, do, value in damage:
            value = min(value, tgt.squad.soldiers)
            att.killed += value
            losses[tgt] = losses.get(tgt, 0) + value
            morale = TACTICS["morale_rate"] * value / tgt.start * att.squad.mul("morale_damage")
            if not tgt.squad.flag("fearless"):
                bonus = att.squad.fx.get("shock", 0)
                bonus += {"charge": TACTICS["charge_shock"], "flank": TACTICS["flank_shock"]}.get(do, 0)
                morale += bonus * min(1.0, att.squad.soldiers / TACTICS["shock_size"])
            shocks[tgt] = shocks.get(tgt, 0) + morale
        for f, value in losses.items():
            whole = int(value)
            whole += self.rng.random() < value - whole
            f.squad.soldiers = max(0, f.squad.soldiers - whole)
        for f, value in shocks.items():
            f.squad.morale -= value * self.auras[id(f.army)]
        for f in everyone:
            f.killed = round(f.killed)
            if f.do == "charge":
                f.charged = True
            if f.cooldown > 0:
                f.cooldown -= 1

        # 潰逃與其連帶影響（同回合只連鎖一次）
        routed = [f for f in everyone if f.squad.soldiers <= 0 or f.squad.morale <= 0]
        for f in routed:
            f.status = "routed"
        for f in routed:
            for ally in self.active(f.side):
                if not ally.squad.flag("fearless"):
                    ally.squad.morale -= TACTICS["rout_shock"] * f.start / 100 * self.auras[id(ally.army)]
        for f in everyone:
            if f.active and f.squad.morale <= 0:
                f.status = "routed"

        # 撤退與換排
        for f in everyone:
            if not f.active:
                continue
            if f.do == "retreat":
                f.status = "withdrawn"
            elif f.do == "shift":
                front = sum(1 for x in self.active(f.side) if x.row == "front")
                if f.row == "front":
                    f.row = "rear"
                elif front < RULES["front_limit"]:
                    f.row = "front"
            elif f.do == "guard":
                f.squad.morale = min(f.squad.max_morale, f.squad.morale + TACTICS["guard_morale"])
        self.log.append(self.snapshot())

    def counter_damage(self, guard, charger):
        """堅守的長柄兵對突擊者的反擊（與其普通攻擊同公式，再乘 counter）。"""
        s = guard.squad
        value = self.expected(guard, charger, "attack") * TACTICS["counter"]
        return value if s.melee else value / 2

    # ---------------------------------------------------------------- 收尾
    def finish(self):
        alive = {side: self.active(side) for side in SIDES}
        if alive["west"] and alive["east"]:
            winner = None
            outcome = "undecided"
        elif alive["west"] or alive["east"]:
            winner = "west" if alive["west"] else "east"
            outcome = "decided"
        else:
            winner = None
            outcome = "collapse"

        lost_value = {}
        summary = {}
        for side in SIDES:
            foe_mounted = any(f.squad.mounted for f in alive[other(side)])
            before = sum(f.start for f in self.fighters[side])
            value = 0.0
            for f in self.fighters[side]:
                s = f.squad
                casualties = f.start - s.soldiers
                if winner == other(side) and s.soldiers > 0:
                    rate = TACTICS["pursuit_routed" if f.status == "routed" else "pursuit_withdrawn"]
                    rate *= s.mul("pursuit_taken") * (TACTICS["pursuit_mounted"] if foe_mounted else 1.0)
                    s.soldiers -= int(round(s.soldiers * rate))
                s.soldiers += int(casualties * min(0.9, RULES["wounded_return"] + s.fx.get("wounded", 0)))
                value += (f.start - s.soldiers) * s.price
                if f.status == "routed":
                    s.morale = max(s.morale, s.max_morale * TACTICS["rout_morale"])
                elif winner == side:
                    s.morale = min(s.max_morale, s.morale + TACTICS["victory_morale"])
                s.morale = max(s.morale, 1.0)
            lost_value[side] = value
            after = sum(f.squad.soldiers for f in self.fighters[side])
            summary[side] = {"before": before, "after": after}
        return {"outcome": outcome, "winner": winner, "lost_value": lost_value, "summary": summary,
                "rounds": self.round}

    def snapshot(self):
        """供回放使用的精簡紀錄。"""
        return [[f.id, f.squad.soldiers, round(max(0, f.squad.morale)), f.row, f.status,
                 f.do, f.target.id if f.target else None, f.killed]
                for side in SIDES for f in self.fighters[side]]
