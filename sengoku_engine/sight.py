"""視野、報告與給玩家的狀態：誰看得見什麼、看得多清楚、消息幾天後才到，以及每天要傳給各國的資料。

每天早晨把全國的實況記成一頁（Page）。某地離居城有幾天的使番路程，該國今天讀到的就是幾天前那一頁裡、當時看得見的內容；
讀到的城池情況抄進各國自己的帳本（faction.book），沒有新消息的城就停留在上次所知的樣子。
"""
from __future__ import annotations

import copy
import marshal
import zlib

from . import catalog, realm
from .battle import Lazy
from .catalog import RULES, TERRAIN
from .climate import date
from .model import LIVE, OUTSIDE
from .realm import GUISES, REALM, ROUTES

HIDING = 0.3                # 地形掩蔽達到這個程度，埋伏的部隊才不會被發現
FAR, NEAR, DEEP = 1, 2, 3   # 情報的詳細程度：遠望、偵知、內情
COLUMNS = (*LIVE, "seen", "probed", "delay", "visible", "garrison")     # 城池每天會變動的欄位
OWNER, SEEN, PROBED, DELAY, VISIBLE, GARRISON = 0, *(COLUMNS.index(name) for name in COLUMNS[len(LIVE):])
SECRETS = ("gold", "rice", "soldiers", "techs", "home")     # 要在對方居城有細作才知道的國情


def relation(fid, owner):
    return "neutral" if owner is None else "me" if owner == fid else owner


def roster(aid):
    """部隊 id 的排序依據：先依國家，再依編號（F2-10 排在 F2-9 之後）。"""
    fid, _, number = aid.partition("-")
    return int(fid[1:]), int(number)


def glimpse(view, detail):
    """依情報的詳細程度，遮去部隊資料中看不出來的部分。遠望的人數與戰力由 Vision.estimate() 另外填入。"""
    if detail >= DEEP:
        return {**view, "detail": DEEP}
    seen = {**view, "detail": detail, "destination": None, "route": None, "food": None, "max_food": None, "guise": None}
    if detail == NEAR:
        seen["squads"] = [{**s, "morale": None, "max_morale": None, "training": None} for s in view["squads"]]
        return seen
    return {**seen, **dict.fromkeys(("formation", "pace", "siege_mode", "leader", "siege", "soldiers", "power")),
            "ships": {}, "hired": 0, "squads": []}


class Page:
    """某天早晨的全國實況與各國當時的視野。"""

    def __init__(self, day):
        self.day = day
        self.rows = {}          # {城: City.live()}
        self.views = {}         # {部隊 id: 完整資料}
        self.near = {}          # {城: [（國家, 部隊 id, 是否在路上）]}，不含隱蔽的部隊
        self.walled = {}        # {城: [（國家, 部隊 id）]}，守在自家城牆後的部隊
        self.veiled = {}        # {城: [（國家, 部隊 id, 看得穿的國家）]}，隱蔽在城內的部隊
        self.places = {}        # {國家: {部隊 id: （地點, 地點）}}
        self.outlook = {}       # {國家: （{城: 詳細程度}, 路上看得清楚的城, {城: 假情報的倍率}）}
        self.courts = {}        # {國家: 國情}
        self.confess = {}       # {國家: [（派出細作的國家, 捕獲的城）]}，被捕的細作招出的國情
        self.blobs = {}         # 序列化好的部隊資料，由看得到的國家共用

    def blob(self, aid, detail):
        data = self.blobs.get((aid, detail))
        if data is None:
            data = self.blobs[aid, detail] = marshal.dumps(glimpse(self.views[aid], detail))
        return data


class Sight:
    """某國所知的全國城池。給本機玩家用 full()；獨立行程的玩家記得上次的內容，用 since() 只傳變動。"""

    def __init__(self, book, fresh, serial, order):
        self.book, self.fresh, self.serial, self.order = book, fresh, serial, order

    def full(self):
        return {cid: dict(zip(COLUMNS, self.book[cid])) for cid in self.order}

    def since(self, last):
        """last：對方記得的上一份 Sight；沒有或不是前一次的就傳全部。"""
        known = last is not None and last.serial + 1 == self.serial
        return [(cid, *self.book[cid]) for cid in (self.fresh if known else self.order)]


class Vision:
    """Match 的一部分：視野、報告、各國的 state。"""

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

    def posts(self, faction, owned=None):
        """觀測點：{（城, 視野半徑, 對城內部隊的詳細程度, 斥候範圍）}；斥候範圍 0 只看得清路上，1 連鄰城也看得清，-1 沒有。"""
        if owned is None:
            owned = [c.id for c in self.cities.values() if c.owner == faction.id]
        spots = {(cid, 1 + self.cities[cid].fx.get("vision", 0), NEAR, -1) for cid in owned}
        weather = self.climate.weather
        for army in faction.armies:
            scouts = army.scouts
            at = army.city or army.road["from"]
            reach = 1 + scouts - (weather[self.cities[at].region] == "fog")
            if army.city:
                spots.add((army.city, reach, DEEP if army.stealth else NEAR, scouts and reach - 1 or -1))
            else:
                for end in (army.road["from"], army.road["to"]):
                    spots.add((end, max(0, reach - 1), NEAR if scouts else FAR, 0))
        return spots

    def own_outlook(self, faction, owned=None):
        """只靠自己的城池、部隊與細作得到的視野：（{城: 詳細程度}, 路上看得清楚的城）。"""
        spots = self.posts(faction, owned)
        spies = frozenset(c for c, spy in faction.spies.items() if spy["inside"] and spy["act"] != "guard")
        before = self.sighted.get(faction.id)
        if before and before[0] == (spots, spies):      # 日終與隔天早上看到的通常一樣
            return before[1]
        levels, patrol = {}, set()
        for city, radius, detail, sweep in spots:
            for c in self.around(city, radius):
                levels.setdefault(c, FAR)
            if sweep > 0:
                for c in self.around(city, sweep):
                    levels[c] = max(levels.get(c, 0), NEAR)
                    patrol.add(c)
            elif sweep == 0:
                patrol.add(city)
            levels[city] = max(levels[city], detail)
        levels.update(dict.fromkeys(spies, DEEP))
        self.sighted[faction.id] = (spots, spies), (levels, patrol)
        return levels, patrol

    def glances(self, alive, owned):
        """同一時刻各國各自的視野 {國家: own_outlook()}；盟友會互相用到，先算好就不必重算。"""
        return {f.id: self.own_outlook(f, owned[f.id]) for f in alive}

    def outlook(self, faction, owned=None, glances=None):
        """視野，包含盟友分享的部分。glances：已經算好的 glances()。"""
        levels, patrol = glances[faction.id] if glances else self.own_outlook(faction, owned)
        for other in faction.pacts:
            if self.allied(faction.id, other):
                more, roads = glances[other] if glances else self.own_outlook(self.factions[other])
                levels, patrol = dict(levels), patrol | roads
                for c, detail in more.items():
                    levels[c] = max(levels.get(c, 0), detail)
        return levels, patrol

    def vision(self, faction, owned=None):
        """此刻看得見的城池。"""
        return set(self.outlook(faction, owned)[0])

    def hidden(self, army):
        """敵軍從遠處看不見的部隊：全隊隱密，或埋伏在掩蔽夠多的地方。"""
        if army.stealth:
            return True
        if army.pace != "ambush" or army.moved:
            return False
        terrain = self.cities[army.city].terrain if army.city else ROUTES[army.road["kind"]]["terrain"]
        return TERRAIN[terrain]["cover"] >= HIDING

    def behind_walls(self, army):
        """守在自己或盟國城裡的部隊：從遠處只看得到城牆，看不出裡面有沒有人。"""
        owner = army.city and self.cities[army.city].owner
        return bool(owner) and (owner == army.side or self.allied(owner, army.side))

    def manned(self, fid, cid, owner, detail, page):
        """城裡有沒有守軍：True、False，或 None（從遠處看不出來）。隱蔽的守軍只有看得穿的國家才知道。"""
        if owner is None:
            return False
        if detail < NEAR and owner != fid and not self.allied(fid, owner):
            return None
        return cid in page.walled or any([(side == owner or self.allied(side, owner)) and (detail == DEEP or fid in viewers)
                                          for side, _, viewers in page.veiled.get(cid, ())])

    # ---------------------------------------------------------------- 報告
    def write_page(self, alive, owned):
        """記下今天早晨的實況。"""
        page = Page(self.day)
        page.confess, self.confessions = self.confessions, {}
        page.rows = {c.id: c.live() for c in self.cities.values()}
        before, glances = self.diary[0] if self.diary else page, self.glances(alive, owned)
        for faction in alive:
            fid = faction.id
            places = page.places[fid] = {}
            for army in faction.armies:
                view = army.view()
                if before.views.get(army.id) == view:       # 和昨天一模一樣：序列化好的資料也可以沿用
                    view = before.views[army.id]
                    page.blobs.update({key: before.blobs[key] for key in ((army.id, detail) for detail in (FAR, NEAR, DEEP)) if key in before.blobs})
                page.views[army.id] = view
                road = army.road
                places[army.id] = ends = (road["from"], road["to"]) if road else (army.city, army.city)
                if not self.hidden(army) and self.behind_walls(army):
                    page.walled.setdefault(army.city, []).append((fid, army.id))
                elif not self.hidden(army):
                    for c in ends if road else ends[:1]:
                        page.near.setdefault(c, []).append((fid, army.id, bool(road)))
                elif army.city:
                    viewers = {self.cities[army.city].owner, *self.garrison.get(army.city, ())}
                    page.veiled.setdefault(army.city, []).append((fid, army.id, viewers))
            page.outlook[fid] = (*self.outlook(faction, glances=glances),
                                 {c: spy["lie"] for c, spy in faction.spies.items() if spy["inside"] and spy["lie"]})
            page.courts[fid] = {"gold": faction.gold, "rice": round(faction.rice), "soldiers": faction.soldiers,
                                "techs": list(faction.techs), "home": faction.home}
        if self.diary and self.diary[0].day == self.day:
            page.confess = {**self.diary[0].confess, **page.confess}
            self.diary[0] = page
        else:
            self.diary.appendleft(page)
        return page

    def open_book(self, faction):
        """開局時的帳本：自己的城一清二楚，視野內的城只知道城外看得到的；其餘除了地圖上的資料，一無所知（None）。"""
        levels, delays = self.own_outlook(faction)[0], self.rides(faction)[0]
        faction.book = {}
        for cid, city in self.cities.items():
            row, mine, near = city.live(), city.owner == faction.id, cid in levels
            outside = (relation(faction.id, row[0]), *row[1:OUTSIDE]) if near else (None,) * OUTSIDE
            inside = row[OUTSIDE:] if mine else (None,) * (len(LIVE) - OUTSIDE)
            faction.book[cid] = (*outside, *inside, 0 if near else None, 0 if mine else None, delays[cid], near,
                                 False if near and city.owner is None else None)
        faction.lit, faction.fresh, faction.serial = set(levels), set(self.cities), 0
        faction.rides = delays
        faction.dossiers = {f.id: {**dict.fromkeys(SECRETS), "techs": [], "spied": None} for f in self.factions.values() if f is not faction}
        faction.count = {}
        for row in faction.book.values():
            faction.count[row[OWNER]] = faction.count.get(row[OWNER], 0) + 1

    def note(self, faction, cid, row, day, inside, delay, manned):
        """把一座城的消息抄進帳本。inside：是否連城內的情況都知道；manned：有沒有守軍，None 為不知道。"""
        book, owner = faction.book, relation(faction.id, row[0])
        old = book[cid]
        if owner != old[OWNER]:
            faction.count[old[OWNER]] -= 1
            faction.count[owner] = faction.count.get(owner, 0) + 1
        hidden = row[OUTSIDE:] if inside else old[OUTSIDE:SEEN]
        book[cid] = (owner, *row[1:OUTSIDE], *hidden, day, day if inside else old[PROBED], delay, True, manned)
        faction.fresh.add(cid)

    def read_reports(self, faction):
        """今天送達的報告：更新帳本，回傳看得見的他國部隊 [（國家, 部隊 id, 詳細程度, 幾天前, 假情報的倍率）]，依 roster() 排列。"""
        fid, (delays, rings) = faction.id, self.rides(faction)
        if faction.rides is not delays:             # 使番的路程改變了（遷居城、新的烽火台、被圍）
            if faction.rides is not None:
                for cid, row in faction.book.items():
                    if row[DELAY] != delays[cid]:
                        faction.book[cid] = (*row[:DELAY], delays[cid], *row[VISIBLE:])
                        faction.fresh.add(cid)
            faction.rides = delays
        friends = {o for o in faction.pacts if self.allied(fid, o)}
        lit, found, done = set(), [], set()
        for late, page in enumerate(self.diary):
            ring = rings[late]
            if not ring or fid not in page.outlook:
                continue
            for sender, c in page.confess.get(fid, ()):
                if c in ring and sender in page.courts:
                    faction.dossiers[sender].update(page.courts[sender], spied=page.day)
            levels, patrol, lies = page.outlook[fid]
            spots = levels.keys() & ring
            best = {}
            for c in spots:
                detail, row = levels[c], page.rows[c]
                owner = row[0]
                lie = lies.get(c) if owner != fid else None
                if lie:
                    row = self.falsify(row, lie)
                self.note(faction, c, row, page.day, detail == DEEP or owner == fid or owner in friends, late, self.manned(fid, c, owner, detail, page))
                if owner and owner != fid and owner in page.courts and page.courts[owner]["home"] == c:
                    if detail == DEEP:
                        faction.dossiers[owner].update(page.courts[owner], spied=page.day)
                    elif owner in friends:
                        faction.dossiers[owner]["home"] = c
                for side, aid, road in page.near.get(c, ()):
                    if side != fid:
                        level = DEEP if side in friends else detail if not road else NEAR if c in patrol else FAR
                        if best.get(aid, (0, 0))[1] < level:
                            best[aid] = side, level, None if road else lie
                for side, aid in page.walled.get(c, ()):
                    if side != fid and (detail >= NEAR or side in friends):
                        best[aid] = side, DEEP if side in friends else detail, lie
                for side, aid, viewers in page.veiled.get(c, ()):
                    if side != fid and (detail == DEEP or fid in viewers):
                        best[aid] = side, detail, lie
            lit |= spots
            found += [(side, aid, level, late, lie) for aid, (side, level, lie) in best.items() if aid not in done]
            done.update(best)
        for cid in faction.lit - lit:               # 今天沒有新消息的城
            faction.book[cid] = (*faction.book[cid][:VISIBLE], False, None)
            faction.fresh.add(cid)
        faction.lit = lit
        return sorted(found, key=lambda row: roster(row[1]))        # 城池是從集合取出的，順序每次執行都不同

    def own_reports(self, faction):
        """自己部隊的最新報告：[（部隊 id, 幾天前）]。遠方的部隊看到的是使番出發時的樣子，連覆沒的消息也會遲到。"""
        fid, delays = faction.id, self.rides(faction)[0]
        now = self.diary[0].places[fid]
        if not any([any([delays[a] for a, _ in page.places.get(fid, {}).values()]) for page in self.diary]):
            return [(aid, 0) for aid in now]
        result, gone, oldest = {}, set(), {}
        for late, page in enumerate(self.diary):
            for aid, (a, b) in page.places.get(fid, {}).items():
                if aid in result or aid in gone:
                    continue
                days = min(delays[a], delays[b])
                if aid not in now and aid not in oldest and days < late:    # 噩耗已經傳到
                    gone.add(aid)
                    continue
                oldest[aid] = late
                if days <= late:
                    result[aid] = late
        order = [*now, *(aid for aid in oldest if aid not in now)]
        return [(aid, result.get(aid, oldest[aid])) for aid in order if aid in oldest]

    def falsify(self, row, lie):
        """被收買的細作送回的城內情況：存糧與民忠也一併誇大或縮小。"""
        row = list(row)
        for name in ("loyalty", "stores"):
            i = LIVE.index(name)
            row[i] = round(min(100, row[i] * lie), 1)
        return tuple(row)

    def estimate(self, fid, view, day):
        """遠望估計的（人數, 戰力）：有誤差，且受虛張聲勢與偃旗息鼓影響；幾天內對同一支部隊的估計不變。"""
        rule = REALM["intel"]
        noise = zlib.crc32(f"{self.murk}{fid}{view['id']}{day // 4}".encode()) % 2001 / 1000 - 1
        men = view["soldiers"] * GUISES[view["guise"]]["seems"] * (1 + rule["blur"] * noise)
        men = max(10, round(men, 2 - len(str(int(men)))) if men >= 100 else round(men, -1))
        return int(men), round(men * rule["typical"], 1)

    def foe_view(self, fid, page, side, aid, detail, lie):
        """某支他國部隊在 fid 眼中的樣子（不含 faction 與 seen）。"""
        return self.appearance(fid, page.views[aid], page.day, detail, lie)

    def appearance(self, fid, view, day, detail, lie=None):
        """某天的一支他國部隊，以某種詳細程度看起來的樣子。"""
        if detail == FAR:
            men, power = self.estimate(fid, view, day)
            return {**glimpse(view, FAR), "soldiers": men, "power": power}
        if not lie:
            return glimpse(view, detail)
        view = {**view, "soldiers": max(1, round(view["soldiers"] * lie)), "power": round(view["power"] * lie, 1),
                "siege": round(view["siege"] * lie, 1),
                "squads": [{**s, "soldiers": max(1, round(s["soldiers"] * lie)), "power": round(s["power"] * lie, 1)} for s in view["squads"]]}
        return glimpse(view, detail)

    # ---------------------------------------------------------------- 給玩家的狀態
    def pack_static(self):
        """整場不變、各國共用的地圖資料；由 worker.expand() 依各國的城池順序展開。"""
        names = list(self.cities)
        return {"names": names, "live": list(COLUMNS), "distance": [[self.distance[a][b] for b in names] for a in names],
                "cities": {c.id: c.fixed() for c in self.cities.values()}}

    def packed(self, fid):
        """玩家是否接受精簡格式（獨立行程）；格式由 worker.Atlas 還原。"""
        return getattr(self.players[fid], "packed", False)

    def sight(self, faction):
        """城池狀態：精簡格式給 Sight（傳送時只送變動），否則直接給完整內容。"""
        faction.serial += 1
        sight = Sight(faction.book, faction.fresh, faction.serial, self.order[faction.id])
        faction.fresh = set()
        return sight if self.packed(faction.id) else sight.full()

    def nations(self):
        """人人皆知的各國名聲。"""
        return {f.id: {"name": f.name, "alive": f.alive, "doctrine": f.doctrine, "prestige": round(f.prestige)}
                for f in self.factions.values()}

    @staticmethod
    def dossiers(faction):
        """我方所知的各國情況：城數依自己的帳本計算，國情是上次探得的。"""
        return {f: {"cities": faction.count.get(f, 0), **known} for f, known in faction.dossiers.items()}

    def me(self, faction, income, farm, owned=None):
        """自己的完整資料。"""
        fid = faction.id
        return {
            "id": fid, "name": faction.name, "home": faction.home, "moving": faction.moving, "cities": faction.count.get("me", 0), "soldiers": faction.soldiers,
            "gold": faction.gold, "income": income, "upkeep": self.upkeep(faction),
            "rice": round(faction.rice), "harvest": farm, "ration": round(faction.soldiers * RULES["ration"]),
            "doctrine": faction.doctrine, "tax": faction.tax, "prestige": round(faction.prestige, 1), "techs": list(faction.techs), "research": list(faction.queue),
            "knowledge": round(faction.knowledge, 1), "study": round(self.study(faction, owned), 1),
            "ships": dict(faction.ships), "leaders": len(faction.leaders), "max_leaders": faction.leader_limit, "max_armies": faction.army_limit,
            "pacts": {o: dict(p) for o, p in faction.pacts.items()},
            "offers": {f.id: {k: f.offers[fid][k] for k in ("kind", "days", "until")} for f in self.factions.values()
                       if f.alive and fid in f.offers and f.offers[fid]["arrive"] <= self.day},
            "couriers": [{"arrive": c["arrive"], "sent": c["sent"], "order": c["order"]} for c in faction.couriers],
            "spies": {c: {"act": s["act"], "arrive": s["arrive"], "inside": s["inside"], "since": s["since"]} for c, s in faction.spies.items()},
            "max_spies": self.spy_limit(faction), "turned": self.turned(faction), "silent": sorted(self.silent(faction)),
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
        faction = self.factions[fid]
        self.open_book(faction)
        known, public = self.dossiers(faction), self.nations()
        tables = {name: getattr(source, name.upper()) for source, names in (
            (catalog, ("units", "weapons", "armors", "gears", "formations", "weather", "terrain", "night", "tactics", "vs_armor", "stamina")),
            (realm, ("seasons", "climates", "routes", "castles", "traits", "buildings", "techs", "doctrines", "leaders", "ships",
                     "paces", "guises", "sieges", "pacts", "missions", "plots"))) for name in names}
        return {
            "me": self.me(faction, income[fid], farm[fid], owned[fid]),
            "factions": {f: {**public[f], **known[f]} for f in known},
            "rules": copy.deepcopy(RULES), "realm": copy.deepcopy(REALM), "catalog": tables,
            **self.calendar(), "cities": self.sight(faction),
        }

    def command_states(self, alive):
        """各國當天的 state；共用的部分只算一次，每國的部分輪到時才算。"""
        owned, income, farm = self.domains()
        self.set_command(owned)
        for faction in alive:
            if faction.book is None:
                self.open_book(faction)
                faction.dossiers = {f: dict(d) for f, d in faction.dossiers.items()}
        self.write_page(alive, owned)
        nations, calendar = self.nations(), self.calendar()
        errors, self.dawn = {f.id: f.errors for f in alive}, {}
        shared = marshal.dumps(nations) if any([self.packed(f.id) for f in alive]) else None

        def make(fid):
            me = self.factions[fid]
            foes, mine, ghosts, known = self.read_reports(me), self.own_reports(me), self.ghosts(me), self.dossiers(me)
            pages, today = self.diary, self.day
            guess = {aid: self.estimate(fid, pages[late].views[aid], today - late) for _, aid, level, late, _ in foes if level == FAR}
            self.dawn[fid] = self.chronicle(me, foes, mine, guess)
            ids = [aid for _, aid, *_ in foes] + [g["id"] for g in ghosts]
            if self.packed(fid):
                nation = shared
                mine = [(pages[late].blob(aid, DEEP), today - late) for aid, late in mine]
                foes = [(side, pages[late].blob(aid, level) if not lie else marshal.dumps(self.foe_view(fid, pages[late], side, aid, level, lie)),
                         today - late, guess.get(aid))
                        for side, aid, level, late, lie in foes]
                foes += [(g["faction"], marshal.dumps(g), today, None) for g in ghosts]
            else:
                nation = {f: {**info, **known[f]} for f, info in nations.items() if f != fid}
                mine = [{**glimpse(pages[late].views[aid], DEEP), "seen": today - late} for aid, late in mine]
                foes = [{**self.foe_view(fid, pages[late], side, aid, level, lie), "faction": side, "seen": today - late}
                        for side, aid, level, late, lie in foes] + [{**g, "seen": today} for g in ghosts]
            if ghosts:          # 虛報的部隊依編號排進真的部隊之間，從順序看不出真假
                foes = [foe for _, foe in sorted(zip(ids, foes), key=lambda row: roster(row[0]))]
            return {**calendar, "me": self.me(me, income[fid], farm[fid], owned[fid]), "factions": nation, **({"known": known} if nation is shared else {}),
                    "cities": self.sight(me), "my_armies": mine, "enemy_armies": foes,
                    "events": me.events, "errors": errors[fid]}
        return Lazy([f.id for f in alive], make)

    def chronicle(self, faction, foes, mine, guess):
        """某國今天早上所知的情況，供回放切換視角；早晨的報告就是前一天日終的樣子，所以寫進前一格。只記變動。

        foes：[（國家, 部隊 id, 詳細程度, 幾天前, 假情報倍率）]；mine：[（部隊 id, 幾天前）]；guess：{遠望到的部隊: estimate()}。
        """
        fid, today, note = faction.id, self.day, {}
        drawn, changed = self.drawn.get((fid, "cities")), []
        # 看得見的城每天都有新消息，所以都在 faction.fresh 裡；其餘的城和上次一樣，不必再看
        for cid in faction.book if drawn is None else faction.fresh:
            row = faction.book[cid]
            late, manned = row[DELAY] if row[VISIBLE] else -1, row[GARRISON]
            # 每天都更新的城內情況只記「是否更新」，不記日期
            now = row[OWNER], late, (late >= 0 and row[PROBED] == today - late) + 2 * (0 if manned is None else 1 + manned)
            if drawn is None or drawn[cid] != now:
                changed.append((self.place[cid], cid, now))
        self.drawn.setdefault((fid, "cities"), {}).update({cid: now for _, cid, now in changed})
        note["cities"] = [(i, *now) for i, _, now in sorted(changed)]
        seen = {}
        for _, aid, level, late, lie in foes:
            view = self.diary[late].views[aid]
            seen[aid] = level, late, guess[aid][0] if level == FAR else round(view["soldiers"] * lie) if lie else 0
        seen.update({aid: (4, late, 0) for aid, late in mine if late})
        old = self.drawn.get((fid, "armies"), {})
        self.drawn[fid, "armies"] = seen
        note["armies"] = [(aid, *now) for aid, now in seen.items() if old.get(aid) != now] + [(aid, 0, 0, 0) for aid in old if aid not in seen]
        note["ghosts"] = self.news((fid, "ghosts"), [[g["name"], g["as"], g["by"], g["men"], g["road"]["from"], g["road"]["to"],
                                                      round(g["road"]["done"] / g["road"]["length"], 2)] for g in faction.ghosts])
        note["court"] = self.news((fid, "court"), [faction.home, [[c, s["act"], s["inside"], bool(s["lie"])] for c, s in faction.spies.items()],
                                                   len(faction.couriers), sorted(self.silent(faction))])
        return note

    def events_for(self, faction, levels):
        """把當日事件轉成玩家視角：[（幾天後送達, 事件）]。

        只包含與自己有關、或發生在視野內的事；滅國與盟約人人皆知。從發生地送到居城需要時間。
        """
        result, delays = [], self.rides(faction)[0]
        for item in self.day_events:
            mine = faction.id in item["involved"]
            spots = [item["city"]] if item.get("city") else item.get("road") or ()
            if not (mine or item["type"] in ("eliminated", "end", "pact") or (not item.get("private") and any([c in levels for c in spots]))):
                continue
            view = {k: v for k, v in item.items() if k not in ("involved", "private", "veil", "fake")}
            view["mine"], view["day"] = mine, self.day
            if "veil" in item and item["faction"] != faction.id:        # 不知道是誰做的
                view.update(text=item["veil"], faction=None)
            for key in ("faction", "by", "from"):
                if view.get(key) == faction.id:
                    view[key] = "me"
            if "winners" in view:
                view["winners"] = ["me" if f == faction.id else f for f in view["winners"]]
                view["sides"] = {"me" if f == faction.id else f: s for f, s in view["sides"].items()}
            late = min([delays[c] for c in spots], default=0)
            if item["type"] == "envoy" and item["faction"] != faction.id:
                late = self.ride(self.factions[item["faction"]], faction.home)
            result.append((late, view))
        return result

    def deliver_events(self, faction, owned, glances=None):
        """把今天發生的事交給使番，並取出明天早上會送到的消息。"""
        levels = self.outlook(faction, owned, glances)[0]
        faction.mail += [(self.day + late, view) for late, view in self.events_for(faction, levels)]
        faction.events = sorted([view for day, view in faction.mail if day <= self.day], key=lambda e: (not e["mine"], e["type"] == "envoy"))[:SEEN_EVENTS]
        faction.mail = [row for row in faction.mail if row[0] > self.day]


SEEN_EVENTS = 60                # 每天最多回報給玩家的事件數
