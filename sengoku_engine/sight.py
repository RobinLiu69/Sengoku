"""視野與給玩家的狀態：誰看得見什麼，以及每天要傳給各國的資料。"""
from __future__ import annotations

import copy
import marshal

from . import catalog, realm
from .battle import Lazy
from .catalog import RULES, TERRAIN
from .climate import date
from .model import LIVE
from .realm import REALM, ROUTES

HIDING = 0.3            # 地形掩蔽達到這個程度，埋伏的部隊才不會被發現


def relation(fid, owner):
    return "neutral" if owner is None else "me" if owner == fid else owner


class Survey:
    """某一刻全國城池的公開狀態，各國共用；同時記下與前一份的差別。"""

    def __init__(self, cities, before=None):
        self.now = {c.id: c.live() for c in cities.values()}
        self.serial = before.serial + 1 if before else 0
        self.changed = {cid for cid, row in self.now.items() if row != before.now[cid]} if before else set(self.now)


class Sight:
    """某國眼中的全國城池。給本機玩家用 full()；獨立行程的玩家記得上次的內容，用 since() 只傳變動。"""

    def __init__(self, survey, fid, seen, order):
        self.survey, self.fid, self.seen, self.order = survey, fid, seen, order

    def row(self, cid):
        owner, *rest = self.survey.now[cid]
        return cid, relation(self.fid, owner), *rest, cid in self.seen

    def full(self):
        columns = [*LIVE, "visible"]
        return {cid: dict(zip(columns, row)) for cid, *row in map(self.row, self.order)}

    def since(self, last):
        """last：對方記得的上一份 Sight；沒有或不是前一次的就傳全部。"""
        if last is None or last.survey.serial + 1 != self.survey.serial:
            return [self.row(cid) for cid in self.order]
        return [self.row(cid) for cid in self.survey.changed | (self.seen ^ last.seen)]


class Vision:
    """Match 的一部分：視野、可見的部隊、各國的 state。"""

    # ---------------------------------------------------------------- 視野
    def around(self, city, radius):
        """某城 radius 步以內的所有城池（含自己）。"""
        found = self.reach.get((city, radius))
        if found is None:
            found = ring = {city}
            for _ in range(radius):
                ring = {n for c in ring for n in self.cities[c].neighbors}
                found = found | ring
            self.reach[city, radius] = found
        return found

    def own_vision(self, faction, owned=None):
        """只靠自己的城池與部隊看得見的城池。owned：該國的城池 id，省略時現查。"""
        if owned is None:
            owned = [c.id for c in self.cities.values() if c.owner == faction.id]
        spots = {(cid, 1 + self.cities[cid].fx.get("vision", 0)) for cid in owned}
        weather = self.climate.weather
        for army in faction.armies:
            reach = 1 + max([s.fx.get("army_scout", 0) for s in army.squads], default=0)
            at = army.city or army.road["from"]
            if weather[self.cities[at].region] == "fog":
                reach -= 1
            if army.city:
                spots.add((army.city, reach))
            else:
                spots.add((army.road["from"], max(0, reach - 1)))
                spots.add((army.road["to"], max(0, reach - 1)))
        before = self.sighted.get(faction.id)
        if before and before[0] == spots:       # 日終與隔天早上看到的通常一樣
            return before[1]
        seen = set().union(*[self.around(city, radius) for city, radius in spots])
        self.sighted[faction.id] = spots, seen
        return seen

    def vision(self, faction, owned=None):
        """看得見的城池，包含盟友分享的視野。"""
        seen = self.own_vision(faction, owned)
        for other in faction.pacts:
            if self.allied(faction.id, other):
                seen = seen | self.own_vision(self.factions[other])
        return seen

    def hidden(self, army):
        """敵軍從遠處看不見的部隊：全隊隱密，或埋伏在掩蔽夠多的地方。"""
        if army.stealth:
            return True
        if army.pace != "ambush" or army.moved:
            return False
        terrain = self.cities[army.city].terrain if army.city else ROUTES[army.road["kind"]]["terrain"]
        return TERRAIN[terrain]["cover"] >= HIDING

    def sightings(self):
        """列出每支部隊會在哪裡被看見：[（國家, 地點, 地點, 部隊 id）]，以及 {國家: 直接看穿的隱密部隊}。

        隱密部隊只有城主與同城的國家看得見，在路上則完全看不見，所以地點改記成部隊自己的 id。
        """
        rows, exposed = [], {}
        for faction in self.factions.values():
            for army in faction.armies:
                if not self.hidden(army):
                    spots = (army.city, army.city) if army.city else (army.road["from"], army.road["to"])
                    rows.append((faction.id, *spots, army.id))
                elif army.city:
                    for fid in {self.cities[army.city].owner, *self.garrison.get(army.city, ())}:
                        exposed.setdefault(fid, set()).add(army.id)
                    rows.append((faction.id, army.id, army.id, army.id))
        return rows, exposed

    # ---------------------------------------------------------------- 給玩家的狀態
    def pack_static(self):
        """整場不變、各國共用的地圖資料；由 worker.expand() 依各國的城池順序展開。"""
        names = list(self.cities)
        return {"names": names, "live": list(LIVE), "distance": [[self.distance[a][b] for b in names] for a in names],
                "cities": {c.id: c.fixed() for c in self.cities.values()}}

    def packed(self, fid):
        """玩家是否接受精簡格式（獨立行程）；格式由 worker.Atlas 還原。"""
        return getattr(self.players[fid], "packed", False)

    def sight(self, fid, seen):
        """城池狀態：精簡格式給 Sight（傳送時只送變動），否則直接給完整內容。"""
        sight = Sight(self.survey, fid, seen, self.order[fid])
        return sight if self.packed(fid) else sight.full()

    def nations(self, owned):
        """各國的公開資料；玩家收到的 factions 不含自己。"""
        return {f.id: {"name": f.name, "alive": f.alive, "cities": len(owned[f.id]), "doctrine": f.doctrine,
                       "techs": list(f.techs), "prestige": round(f.prestige)} for f in self.factions.values()}

    def me(self, faction, cities, income, farm):
        """自己的完整資料。"""
        fid = faction.id
        return {
            "id": fid, "name": faction.name, "home": faction.home, "cities": cities, "soldiers": faction.soldiers,
            "gold": faction.gold, "income": income, "upkeep": self.upkeep(faction),
            "rice": round(faction.rice), "harvest": farm, "ration": round(faction.soldiers * RULES["ration"]),
            "doctrine": faction.doctrine, "tax": faction.tax, "prestige": round(faction.prestige, 1), "techs": list(faction.techs), "research": list(faction.queue),
            "knowledge": round(faction.knowledge, 1), "study": round(self.study(faction), 1),
            "ships": dict(faction.ships), "leaders": len(faction.leaders), "max_leaders": faction.leader_limit,
            "pacts": {o: dict(p) for o, p in faction.pacts.items()},
            "offers": {f.id: dict(f.offers[fid]) for f in self.factions.values() if f.alive and fid in f.offers},
        }

    def calendar(self):
        """日期與天候：各地方的今日天候、明日預報、氣溫，以及今年的收成。"""
        year, season, index = date(self.day)
        climate = self.climate
        return {"day": self.day, "max_days": self.max_days, "year": year, "season": season, "season_day": index,
                "weather": dict(climate.weather), "forecast": dict(climate.forecast), "temperature": dict(climate.temperature),
                "crops": dict(climate.harvest),
                "snow": {r: round(d, 1) for r, d in climate.snow.items()}, "swell": {r: round(d, 1) for r, d in climate.swell.items()}}

    def build_state(self, fid):
        owned, income, farm = self.domains()
        self.survey = self.survey or Survey(self.cities)
        tables = {name: getattr(source, name.upper()) for source, names in (
            (catalog, ("units", "weapons", "armors", "gears", "formations", "weather", "terrain", "night", "tactics", "vs_armor", "stamina")),
            (realm, ("seasons", "climates", "routes", "castles", "traits", "buildings", "techs", "doctrines", "leaders", "ships",
                     "paces", "sieges", "pacts", "plots"))) for name in names}
        return {
            "me": self.me(self.factions[fid], len(owned[fid]), income[fid], farm[fid]),
            "factions": {f: info for f, info in self.nations(owned).items() if f != fid},
            "rules": copy.deepcopy(RULES), "realm": copy.deepcopy(REALM), "catalog": tables,
            **self.calendar(), "cities": self.sight(fid, set(self.cities)),
        }

    def command_states(self, alive):
        """各國當天的 state；共用的部分只算一次，每國的部分輪到時才算。"""
        views = {a.id: a.view() for f in alive for a in f.armies}
        rows, exposed = self.sightings()
        owned, income, farm = self.domains()
        nations, calendar = self.nations(owned), self.calendar()
        errors = {f.id: f.errors for f in alive}
        if any([self.packed(f.id) for f in alive]):     # 每份資料只序列化一次，所有看得到的國家共用
            blobs, all_nations = {aid: marshal.dumps(view) for aid, view in views.items()}, marshal.dumps(nations)
        self.survey = Survey(self.cities, self.survey)

        def make(fid):
            me = self.factions[fid]
            seen = self.vision(me, owned[fid])
            spots = seen | exposed[fid] if fid in exposed else seen
            foes = [(side, aid) for side, a, b, aid in rows if (a in spots or b in spots) and side != fid]
            if self.packed(fid):
                factions, mine = all_nations, [blobs[a.id] for a in me.armies]
                foes = [(side, blobs[aid]) for side, aid in foes]
            else:
                factions, mine = {f: info for f, info in nations.items() if f != fid}, [views[a.id] for a in me.armies]
                foes = [dict(views[aid], faction=side) for side, aid in foes]
            return {**calendar, "me": self.me(me, len(owned[fid]), income[fid], farm[fid]), "factions": factions,
                    "cities": self.sight(fid, seen), "my_armies": mine, "enemy_armies": foes,
                    "events": me.events, "errors": errors[fid]}
        return Lazy([f.id for f in alive], make)

    def events_for(self, faction, seen):
        """把當日事件轉成玩家視角；只包含與自己有關、或發生在視野內的事，滅國與盟約人人皆知。"""
        result = []
        for item in self.day_events:
            mine = faction.id in item["involved"]
            near = item.get("city") in seen or any([c in seen for c in item.get("road") or ()])
            if not (mine or item["type"] in ("eliminated", "end", "pact") or (near and not item.get("private"))):
                continue
            view = {k: v for k, v in item.items() if k not in ("involved", "private")}
            view["mine"] = mine
            for key in ("faction", "by", "from"):
                if view.get(key) == faction.id:
                    view[key] = "me"
            if "winners" in view:
                view["winners"] = ["me" if f == faction.id else f for f in view["winners"]]
                view["sides"] = {"me" if f == faction.id else f: s for f, s in view["sides"].items()}
            result.append(view)
        return sorted(result, key=lambda e: not e["mine"])[:SEEN_EVENTS]


SEEN_EVENTS = 60                # 每天最多回報給玩家的事件數
