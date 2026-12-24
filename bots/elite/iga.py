"""精銳陪練：伊賀流。忍者埋伏、調略與火計，盡量不打硬仗。

由 tools/make_bots.py 產生；可以當作範例閱讀，但要修改請改 tools/ 內的原始檔。
"""

NAME = "伊賀流"
AUTHOR = "精銳陪練"

# ------------------------------------------------------------------ 性格
PEACE = 0.4
TALKS = 7
ENVOYS = 1
FLEET = 1
SAVE = 800
BOLD = 0.8
BRAVE = 1.1
STORM = 1.0
RAID = 'raid'
AMBUSH = True
VOLLEY = True
FEINT = False
PLOT = ['traitor', 'incite', 'forge', 'arson', 'rumor']
PERSUADE = 0.3
NIGHT = 0.55
PATROL = False
STAND = False
BLUFF = False
SNEAK = True
THRIFT = 1200
GROW = 0.16
BIG = 1500
SPEND = 0.8
MUSTER = 80
LEVIES = 3
CORPS = 0.5
REFIT = 0.4
FUSE = 200
RALLY = 0
SPREAD = 0.8
PREDATOR = 1.3
WEARY = 0.6
WORN = 0.55
QUIT = 0.4
TAX = 88
TRUST = False
LIKES = ['shinobi', 'market']
FORM = ['kakuyoku', 'kakuyoku']
FORMS = ['gyorin', 'kakuyoku', 'hoshi', 'ganko', 'hoen']
MARCH_FORM = 'gyorin'
HOME_BUILD = ['market', 'paddy', 'school', 'office']
FRONT_BUILD = ['yagura', 'barracks', 'walls', 'granary']
ARMY_NAMES = ['一番隊', '二番隊', '三番隊', '四番隊', '五番隊']
LEADERS = ['raider', 'schemer', 'sapper']
DOCTRINE = 'shadow'
RESEARCH = ['ninjutsu', 'smithing', 'gunpowder', 'intrigue', 'rakuichi', 'drill', 'irrigation', 'masonry', 'siegecraft', 'tanegashima', 'retainers', 'eight_formations', 'council', 'kenchi']
KITS = {              # 每個角色想要的裝備，由好到差；取得不到就用下一套
    "front": [("ashigaru", "yari", "okegawa", "makibishi"),
              ("ashigaru", "yari", "domaru", "makibishi"),
              ("ashigaru", "nagae_yari", "okegawa", "nobori"),
              ("ashigaru", "nagae_yari", "domaru", "nobori"),
              ("ashigaru", "yari", "domaru", "nobori")],
    "wing": [("ninja", "kusarigama", "kikko", "kemuridama"),
             ("ninja", "katana", "haraate", "kemuridama")],
    "rear": [("archer", "dokuya", "none", "hiya"),
             ("archer", "yumi", "none", "hiya"),
             ("archer", "dokuya", "none", "none"),
             ("archer", "daikyu", "haraate", "none"),
             ("archer", "yumi", "none", "none")],
    "siege": [("ninja", "katana", "none", "hashigo"),
              ("engineer", "kakeya", "haraate", "hashigo"),
              ("ashigaru", "yari", "haraate", "hashigo")],
    "scout": [("hayauma", "bajo_yari", "none", "none")],
}
OPENING = [
    ('百地眾', 'schemer', {'front': 0.45, 'wing': 0.25, 'rear': 0.3}, 390),
    ('下忍一', None, {'siege': 1}, 110),
    ('下忍二', None, {'siege': 1}, 100),
]
SHARES = [
    {'front': 0.45, 'wing': 0.3, 'rear': 0.25},
    {'front': 0.5, 'rear': 0.3, 'siege': 0.2},
]

# ------------------------------------------------------------------ 共同核心（由 tools/make_bots.py 寫入各陪練檔）
CATALOG, RULES, REALM = {}, {}, {}
FULL = {}                                   # 每支部隊的滿編人數
LAST = {}                                   # 每支部隊昨天的（所在城, 目的地）
LAND = {}                                   # {城: 陸路相通的城}
TRACK = {}                                  # 每支敵軍最後的行蹤 {部隊: （日子, 所在或前往的城, 戰力, 國家）}
POSTS = {}                                  # 鎮守後方的部隊 {部隊: 駐紮的城}
EMPTY = {}                                  # 上次確定沒有守軍的日子 {城: 日子}


def build(info):
    CATALOG.update(info["catalog"])
    RULES.update(info["rules"])
    REALM.update(info["realm"])
    home, me = info["cities"][info["me"]["home"]], dict(info["me"], doctrine=DOCTRINE)
    me["techs"] = CATALOG["doctrines"][DOCTRINE].get("techs", [])
    techs = CATALOG["techs"]
    rest = sorted((t for t in techs if t not in RESEARCH), key=lambda t: (techs[t]["cost"], t))
    return {"doctrine": DOCTRINE, "research": RESEARCH + rest, "armies": [
        {"name": name, "formation": "gyorin", "leader": leader, "squads": squads(share, men, me, home)}
        for name, leader, share, men in OPENING]}


def usable(item, me, city):
    """這項道具在這座城能不能取得（needs 任一項成立即可，項內以 + 相連的要全部成立）。"""
    def met(kind, key):
        return (key in me["techs"] if kind == "tech" else key == me["doctrine"] if kind == "doctrine"
                else city["port"] if kind == "port" else city[kind] == key)
    return not item["needs"] or any(all(met(*part.partition(":")[::2]) for part in need.split("+")) for need in item["needs"])


def kit(role, me, city):
    """某個角色目前能用的最好裝備：依 KITS 的順序找第一套可取得的。"""
    for unit, weapon, armor, gear in KITS[role]:
        parts = (("units", unit), ("weapons", weapon), ("armors", armor), ("gears", gear))
        if all(usable(CATALOG[table][key], me, city) for table, key in parts):
            return {"unit": unit, "weapon": weapon, "armor": armor, "gear": gear,
                    "row": {"siege": "front", "scout": "reserve"}.get(role, role)}
    return None


def squads(share, men, me, city):
    """share：{角色: 比例}。取得不到的角色由前排補上。"""
    result, spare = [], 0
    for role, part in share.items():
        gear = kit(role, me, city)
        if gear and men * part >= 10:
            result.append(dict(gear, soldiers=int(men * part)))
        else:
            spare += int(men * part)
    if result and spare:
        result[0]["soldiers"] += spare
    return result


def price(squad):
    return sum(CATALOG[t][squad[k]]["cost"] for t, k in (("units", "unit"), ("weapons", "weapon"), ("armors", "armor"), ("gears", "gear")))


def upgrade(squad, me, city):
    """這支小隊能換上的更好裝備（同兵種、同角色中排在現有裝備前面的），回傳（裝備, 每人費用）或 None。"""
    role = "siege" if squad["gear"] == "hashigo" else squad["row"]
    options = [k for k in KITS.get(role, ()) if k[0] == squad["unit"]]
    now = (squad["unit"], squad["weapon"], squad["armor"], squad["gear"])
    tables = ("weapons", "armors", "gears")
    for option in options[:options.index(now) if now in options else 0]:
        items = [CATALOG[t][key] for t, key in zip(tables, option[1:])]
        if all(usable(item, me, city) for item in items):
            old = [CATALOG[t][key] for t, key in zip(tables, now[1:])]
            cost = sum(i["cost"] - o["cost"] * RULES["equip_refund"] for i, o in zip(items, old) if i is not o)
            return dict(zip(("weapon", "armor", "gear"), option[1:])), max(0, cost)
    return None


def persuasion(state, c, armies):
    """估計勸降這座城的成功率；條件不合時為 0。"""
    me, city, rule = state["me"], state["cities"][c], CATALOG["plots"]["persuade"]
    mine = [a for a in armies if a["city"] == c]
    others = [a for a in state["enemy_armies"] if a["city"] == c]
    if not any(state["cities"][n]["owner"] == "me" for n in city["neighbors"]) or not city["visible"] or others or city["garrison"] is not False:
        return 0
    if city["owner"] != "neutral" and state["day"] - city["probed"] > 10:       # 民忠是很久以前的消息，不能當真
        return 0
    chance = rule["chance"] + rule["siege"] * bool(mine) + rule["hungry"] * (city["stores"] <= 0) + (me["prestige"] - 50) * REALM["prestige"]["persuade"]
    chance += sum(CATALOG["techs"][t]["effects"].get("persuade", 0) for t in me["techs"])
    chance += CATALOG["doctrines"][me["doctrine"]]["effects"].get("persuade", 0) if me["doctrine"] else 0
    chance += CATALOG["leaders"]["envoy"]["persuade"] * any(a["leader"] and a["leader"]["kind"] == "envoy" for a in armies)
    if city["owner"] != "neutral":
        if city["loyalty"] >= rule["loyalty"]:
            return 0
        rival = state["factions"][city["owner"]]["prestige"]
        chance += (rule["loyalty"] - city["loyalty"]) * 0.01 - (rival - 50) * REALM["prestige"]["persuade"]
    return chance


def by_land(cities, start):
    """從這座城走陸路到得了的所有城池。"""
    if start not in LAND:
        found, todo = {start}, [start]
        while todo:
            for n, kind in cities[todo.pop()]["roads"].items():
                if kind != "sea" and n not in found:
                    found.add(n)
                    todo.append(n)
        LAND.update(dict.fromkeys(found, found))
    return LAND[start]


def spot(army):
    return army["city"] or army["road"]["to"]


def presume(cities):
    """還沒打聽到的城先當作一般的中立城來估算，後面的計算就不必處理 None。"""
    for city in cities.values():
        castle, land = CATALOG["castles"][city["castle"]], CATALOG["terrain"][city["terrain"]]
        guess = {"owner": "neutral", "defense": 130 * castle["defense"], "max_defense": 130 * castle["defense"], "dam": 0, "recruit": 100, "recruit_left": 0,
                 "loyalty": REALM["loyalty"]["neutral"], "income": 46 * castle["income"], "farm": 34 * castle["farm"] * land["farm"],
                 "stores": castle["stores"], "buildings": [], "seen": -99, "probed": -99}
        city.update({key: value for key, value in guess.items() if city[key] is None})


# ------------------------------------------------------------------ 情報
def garrisons(state, friends):
    """看不到虛實的敵城裡大概有多少守軍 {城: 戰力}：記得誰走進去過；沒有線索就以己度人，打個折扣。"""
    cities, day, unknown = state["cities"], state["day"], {}
    now = {a["id"]: (day, spot(a), a["power"], a["faction"]) for a in state["enemy_armies"]}
    TRACK.update(now)
    EMPTY.update({c: day for c in cities if cities[c]["garrison"] is False})
    for x, (when, c, power, f) in list(TRACK.items()):
        if day - when > 12:
            del TRACK[x]
        elif x not in now and cities[c]["garrison"] is None and cities[c]["owner"] == f:
            unknown[c] = unknown.get(c, 0) + power
    usual = 0.3 * sum(a["power"] for a in state["my_armies"]) / max(1, len(state["my_armies"]))
    for c, city in cities.items():
        if city["garrison"] is None and city["owner"] not in ("me", "neutral", *friends) and c not in unknown and day - EMPTY.get(c, -99) > 8:
            unknown[c] = usual
    return unknown


def stubborn(city, guard, power):
    """守軍讓圍攻使不上力的程度 0~1。"""
    wall = CATALOG["castles"][city["castle"]]["wall"] * city["defense"] / max(1, city["max_defense"])
    return min(1, guard / max(1, power) / (RULES["garrison"]["ratio"] * (1 - wall)))


def wear_down(state, me, a, city, held, gold):
    """估計各種攻城方式要幾天，選最快的。"""
    low, days = city["castle"] == "water" or city["terrain"] == "marsh", {"encircle": city["stores"] + 6}
    sappers = sum(s["soldiers"] * CATALOG["units"]["engineer"]["siege"] for s in a["squads"] if s["unit"] == "engineer")
    if "siegecraft" in me["techs"] and sappers and not low:
        rule = REALM["mine"]
        days["mine"] = city["defense"] / min(sappers * rule["power"], city["max_defense"] * rule["most"]) / (1 - held / 2)
    if "civil" in me["techs"] and (low or city["terrain"] == "river") and state["temperature"][city["region"]] > 0 and gold > 500:
        rule = REALM["flood"]
        crew = sum(s["soldiers"] * CATALOG["units"][s["unit"]]["effects"].get("digger", 1) for s in a["squads"])
        pace = min(rule["most"], crew / rule["scale"] / (city["max_defense"] + rule["base"]))
        dry = (1 - city["dam"]) / pace
        days["flood"] = dry + max(0, city["stores"] - dry) * rule["spoil"] / (1 + rule["stores"]) + 3
    return min(days, key=lambda k: (days[k], k))


def scouting(state, border, unknown, gold):
    """派細作：探查正要攻打、卻不知虛實的城，查清楚後再送人進去當內應；手頭寬裕時也潛伏在強鄰的居城。"""
    me, cities, day = state["me"], state["cities"], state["day"]
    orders, free = [], me["max_spies"] - len(me["spies"]) if gold >= 900 else 0
    owners = {cities[c]["owner"] for c in border} - {"neutral", *me["pacts"]}

    def send(c, act):
        nonlocal free
        if free > 0 and c not in me["spies"] and all(o["city"] != c for o in orders):
            orders.append({"type": "spy", "city": c, "act": act})
            free -= 1
    marks = {}
    for a in state["my_armies"]:
        c = a["destination"] or a["city"]
        if c in cities and cities[c]["owner"] in owners and (c in unknown or cities[c]["defense"] > 1.5 * a["siege"]):      # 一兩天就能攻下的空城不必費事
            marks[c] = marks.get(c, 0) + a["power"]
    for c in sorted(marks, key=lambda c: (-marks[c], c))[:2]:
        send(c, "stay" if cities[c]["defense"] > 1.5 * sum(a["siege"] for a in state["my_armies"] if c in (a["destination"], a["city"])) else "scout")
    for c, spy in me["spies"].items():          # 戰線已經遠離的細作召回
        if spy["act"] == "stay" and spy["inside"] and c not in marks and cities[c]["owner"] not in owners:
            orders.append({"type": "spy", "city": c, "act": "recall"})
    if gold < 2500 + SAVE * 0.5:
        return orders
    big = max(owners, key=lambda f: (state["factions"][f]["cities"], f), default=None)
    seat = big and state["factions"][big]["home"]
    if not seat and big:                        # 不知道對方居城在哪裡：從看過的城裡挑城牆最高的去探
        seat = max((c for c in cities if cities[c]["owner"] == big and day - cities[c]["probed"] > 40), key=lambda c: (cities[c]["max_defense"], c), default=None)
    if seat and cities[seat]["owner"] == big:
        send(seat, "stay" if state["factions"][big]["home"] else "scout")
    stale = [c for c in border if cities[c]["owner"] in owners and (c in unknown or day - cities[c]["probed"] > 25)]
    if stale:
        send(max(stale, key=lambda c: (c in unknown, cities[c]["income"] * min(60, day - cities[c]["probed"]), c)), "scout")
    return orders


def better_home(state, mine, border):
    """領地擴大後，把居城遷到離前線較近的地方，縮短報告與軍令的路程。"""
    me, cities, distance = state["me"], state["cities"], state["distance"]
    if len(mine) < 6 or not border or state["day"] % 10 or me["gold"] < 3000:
        return None
    def reach(c):
        return sum(distance[c][b] for b in border) / len(border)
    inner = [c for c in mine if cities[c]["loyalty"] >= 60 and cities[c]["visible"] and not any(n in border for n in cities[c]["neighbors"])]
    best = min(inner, key=lambda c: (reach(c), c), default=None)
    return best if best and me["home"] in mine and not me["moving"] and reach(best) < reach(me["home"]) - 12 else None


# ------------------------------------------------------------------ 每日指令
def command(state):
    day, me, cities, distance = state["day"], state["me"], state["cities"], state["distance"]
    mine = [c for c in cities if cities[c]["owner"] == "me"]
    if not mine:
        return []
    friends = set(me["pacts"])
    foes = [a for a in state["enemy_armies"] if a["faction"] not in friends]
    orders, gold = [], me["gold"]
    danger, inside = {}, {}                 # 每座城的敵軍戰力（含正要抵達的），以及已在城內的
    for a in foes:
        danger[spot(a)] = danger.get(spot(a), 0) + a["power"]
        if a["city"]:
            inside[a["city"]] = inside.get(a["city"], 0) + a["power"]
    unknown = garrisons(state, friends)
    for c, power in unknown.items():
        danger[c], inside[c] = danger.get(c, 0) + power, inside.get(c, 0) + power
    ours = {}
    for a in state["my_armies"]:
        ours[spot(a)] = ours.get(spot(a), 0) + a["power"]
    border = {n for c in mine for n in cities[c]["neighbors"] if cities[n]["owner"] != "me" and cities[n]["owner"] not in friends}

    def risk(city):
        """這座城附近的敵軍戰力。"""
        return danger.get(city, 0) + 0.5 * sum(danger.get(n, 0) for n in cities[city]["neighbors"])

    lead = {c: min(distance[c][m] for m in mine) for c in border}       # 離最近的我方城池多遠
    fed = sum(cities[c]["farm"] for c in mine) / RULES["ration"]        # 領地的米長期養得起的兵力
    room_left = fed * 1.1 + me["rice"] / 60 - me["soldiers"]

    # ---- 內政
    loyal = sum(cities[c]["loyalty"] for c in mine) / len(mine)
    rate = "heavy" if loyal > TAX else "light" if loyal < 45 else "normal" if me["tax"] != "heavy" or loyal < 72 else "heavy"
    if rate != me["tax"]:
        orders.append({"type": "tax", "rate": rate})
    need = me["ration"] * 12
    if me["rice"] < need and gold > 300:
        amount = min(int(need - me["rice"]), int(gold * 0.4 / 1.3), 1500)
        if amount > 0:
            orders.append({"type": "trade", "rice": amount})
            gold -= int(amount * 1.3) + 1
    elif me["rice"] > me["ration"] * 150 + 3000:
        orders.append({"type": "trade", "rice": -1500})
    safe = [c for c in mine if not inside.get(c)]
    for c in sorted(safe, key=lambda c: -cities[c]["income"]):
        city = cities[c]
        if gold < THRIFT + SAVE * 0.3 or city["project"] or len(city["buildings"]) >= city["slots"] or city["loyalty"] < 25:
            continue
        front = any(n in border for n in city["neighbors"])
        for b in (FRONT_BUILD if front and risk(c) else HOME_BUILD):
            data = CATALOG["buildings"][b]
            if b in city["buildings"] or (data.get("port") and not city["port"]) or not set(data.get("needs", [])) <= set(me["techs"]):
                continue
            if data["cost"] * 1.5 < gold:
                orders.append({"type": "build", "city": c, "building": b})
                gold -= data["cost"]
            break

    # ---- 外交：向最強的鄰國提議停戰，接受看得上眼的提議
    if len(state["factions"]) > 2:
        rivals = {}
        for c in border:
            owner = cities[c]["owner"]
            if owner != "neutral":
                rivals[owner] = state["factions"][owner]["cities"]
        prey = min(rivals, key=lambda f: (rivals[f], f)) if rivals else None
        for f, offer in me["offers"].items():
            if f != prey and (day + int(f[1:])) % 4 < PEACE * 4:
                orders.append({"type": "pact", "to": f, "kind": offer["kind"], "days": 60})
        if day % TALKS == len(NAME) % TALKS and len(rivals) > 1 and PEACE:
            kind = "alliance" if PEACE > 0.5 and not any(p["kind"] == "alliance" for p in me["pacts"].values()) else "truce"
            for f in sorted((f for f in rivals if f != prey), key=lambda f: (rivals[f], f), reverse=True)[:ENVOYS]:
                orders.append({"type": "pact", "to": f, "kind": kind, "days": 60})
                kind = "truce"

    # ---- 情報
    spies = scouting(state, border, unknown, gold)
    orders += spies
    gold -= sum(REALM["intel"]["spy"][o["act"]] for o in spies if o["act"] != "recall")
    seat = better_home(state, mine, border)
    if seat:
        orders.append({"type": "home", "city": seat})
        gold -= REALM["intel"]["move"]["cost"]

    # ---- 船
    ports = [c for c in safe if cities[c]["port"]]
    if ports and gold > 2500 and sum(me["ships"].values()) < FLEET * (1 + len(mine) / 12):
        ship = next((s for s in ("tekkosen", "atakebune", "sekibune", "kobaya")
                     if set(CATALOG["ships"][s]["needs"]) <= set(me["techs"]) and CATALOG["ships"][s]["cost"] < gold / 2), None)
        if ship:
            orders.append({"type": "ship", "city": ports[0], "ship": ship, "count": 1})
            gold -= CATALOG["ships"][ship]["cost"]

    # ---- 部隊
    armies = sorted(state["my_armies"], key=lambda a: (-a["power"], a["id"]))
    claimed, leaders = {}, me["leaders"]
    pending = {o["order"].get("army") or o["order"].get("squad", "").rpartition("-")[0] for o in me["couriers"]
               if o["order"]["type"] in ("reinforce", "equip", "appoint")}      # 補給的軍令還在路上，不重複下令
    sent = set()                            # 已經決定去向的部隊
    for a in armies:
        sent.add(a["id"])
        FULL[a["id"]] = max(FULL.get(a["id"], 0), a["soldiers"])
        if a["retreating"]:
            continue
        here, at, power = a["city"], spot(a), a["power"]
        home = here in safe and a["id"] not in pending
        # 換裝、補員、任命大將、合併殘部
        if home and gold > SAVE:
            for s in a["squads"]:
                better = upgrade(s, me, cities[here])
                if better and better[1] * s["soldiers"] < gold * REFIT:
                    orders.append({"type": "equip", "squad": s["id"], **better[0]})
                    gold -= better[1] * s["soldiers"]
                    s.update(better[0])
        if home and gold > 400:
            weak = FULL[a["id"]] - a["soldiers"]
            room = cities[here]["recruit_left"] - claimed.get(("men", here), 0)
            grow = int(a["soldiers"] * GROW) if gold > SAVE and a["soldiers"] < BIG + 40 * len(mine) else 0      # 一支部隊太大，就只能顧到一個地方
            amount = int(min(max(weak, grow), room, gold * SPEND / 12, room_left))
            if amount >= 10:
                for s in a["squads"]:
                    part = int(amount * s["soldiers"] / a["soldiers"])
                    items = [CATALOG[t][s[k]] for t, k in (("units", "unit"), ("weapons", "weapon"), ("armors", "armor"), ("gears", "gear"))]
                    if part > 0 and all(usable(i, me, cities[here]) for i in items):
                        orders.append({"type": "reinforce", "squad": s["id"], "soldiers": part})
                        gold -= part * s["price"]
                        room_left -= part
                        claimed["men", here] = claimed.get(("men", here), 0) + part
        if home and not a["leader"] and leaders < me["max_leaders"] and gold > 1500 and a["soldiers"] >= 200:
            orders.append({"type": "appoint", "army": a["id"], "leader": LEADERS[leaders % len(LEADERS)]})
            leaders, gold = leaders + 1, gold - 400
        if home and power < FUSE:
            host = next((b for b in armies if b["city"] == here and b["power"] > power and b["id"] not in claimed), None)
            if host and len(host["squads"]) + len(a["squads"]) <= 12:
                orders.append({"type": "merge", "army": a["id"], "to": host["id"]})
                continue

        # 決定目的地
        morale = sum(s["morale"] * s["soldiers"] for s in a["squads"]) / max(1, sum(s["max_morale"] * s["soldiers"] for s in a["squads"]))
        near = distance[at]
        speed = max(1, a["speed"])
        goal, pace = None, "normal"
        refuge = min(mine, key=lambda c: (near[c], c))
        invaded = [c for c in mine if danger.get(c) and near[c] <= speed * 5 and claimed.get(c, 0) < 2 * danger[c] and danger[c] < (power + 0.7 * (ours.get(c, 0) - power * (at == c))) * 1.15]
        if here not in mine and a["food"] <= near[refuge] / speed * 1.3 + 2:
            goal = refuge                                           # 剩下的兵糧只夠走回去
        elif here in border and not inside.get(here) and danger.get(here, 0) < power * 1.3:
            goal = here                                             # 正在攻城
        elif invaded and home and here in invaded:
            goal = here
        elif invaded:
            goal = min(invaded, key=lambda c: (near[c], c))
            pace = "forced" if near[goal] > speed and morale > 0.8 else "normal"
        elif morale < WEARY or a["soldiers"] < FULL[a["id"]] * WORN:
            goal = here if home else min(mine, key=lambda c: (near[c] + 5 * bool(danger.get(c)), c))
        else:
            best = None
            for c in border:
                guard = danger.get(c, 0) + 0.15 * (cities[c]["owner"] != "neutral") * sum(danger.get(n, 0) for n in cities[c]["neighbors"])
                helpers = claimed.get(c, 0)
                allies = RALLY and sum(b["power"] for b in armies if b["id"] not in sent and b is not a and not b["retreating"] and distance[spot(b)][c] <= near[c] + 0.5 * speed)
                if guard > (power + helpers + RALLY * allies) * BOLD or (helpers > 2 * guard and claimed.get(("siege", c), 0) * 4 > cities[c]["defense"]):
                    continue                                        # 打不過，或已經有足夠的部隊去了
                days = near[c] / speed + (cities[c]["defense"] / max(1, a["siege"])) + 1.5
                if 2.2 * lead[c] / speed > a["max_food"] - 2:       # 離開領地後來回都要吃飯
                    continue
                worth = cities[c]["income"] + 0.4 * cities[c]["farm"] + 25 * (cities[c]["trait"] in LIKES or cities[c]["castle"] in LIKES)
                if state["snow"][cities[c]["region"]] > 5:          # 深雪中行軍太慢，先打別的
                    worth *= 0.6
                score = worth / days / (1 + SPREAD * (helpers > 0 and not guard)) * (PREDATOR if cities[c]["owner"] != "neutral" else 1)
                if best is None or score > best[0] or (score == best[0] and c < best[1]):
                    best = (score, c)
            goal = best[1] if best else None
            if goal is None and here not in mine:
                goal = refuge
            elif goal is None and len(mine) > 30:                   # 前線用不到的部隊分頭鎮守後方，防備海上來的敵軍
                goal = POSTS.get(a["id"])
                taken = [claimed["post"][x] for x in claimed.get("post", ())]
                if goal not in mine or goal in taken:
                    goal = max(mine, key=lambda c: (min((distance[c][p] for p in taken), default=0) - 0.3 * near[c], c))
                POSTS[a["id"]] = claimed.setdefault("post", {})[a["id"]] = goal
        if goal is None or goal == here:
            goal = here
            if home and AMBUSH and any(n in danger for n in cities[here]["neighbors"]):
                pace = "ambush"
            elif here in border and risk(here) > 0.3 * power:                               # 圍城時築陣，防備援軍
                pace = "fortify"
            elif home and PATROL and cities[here]["port"] and a["food"] >= a["max_food"] - 1:       # 出海封鎖敵港
                room = sum(CATALOG["ships"][s]["crew"] * n for s, n in me["ships"].items())
                lanes = [n for n, kind in cities[here]["roads"].items() if kind == "sea" and cities[n]["owner"] not in ("me", "neutral", *friends)]
                if lanes and room >= a["soldiers"] >= 150 and not danger.get(here):
                    goal, pace = max(lanes, key=lambda n: (cities[n]["income"], n)), "patrol"
                    me["ships"] = {}
        if a["at_sea"] and a["pace"] == "patrol" and not a["hired"] and a["food"] > 4:
            goal, pace = a["destination"] or goal, "patrol"
        claimed[goal] = claimed.get(goal, 0) + power
        claimed["siege", goal] = claimed.get(("siege", goal), 0) + a["siege"]
        stuck = goal != here and a["seen"] == day and LAST.get(a["id"]) == (here, goal)      # 昨天就想去卻還在原地：多半是渡海的錢不夠，改走陸路
        LAST[a["id"]] = (here, goal)
        orders.append({"type": "move", "army": a["id"], "to": goal, "route": "land" if stuck and goal in by_land(cities, at) else "any"})
        if pace != a["pace"]:
            orders.append({"type": "pace", "army": a["id"], "pace": pace})
        # 虛實：救援時多立旗幟嚇退敵軍，進攻時隱藏兵力
        guise = "large" if BLUFF and goal != here and goal in mine and power < risk(goal) else "small" if SNEAK and goal in border and cities[goal]["owner"] != "neutral" else "true"
        if guise != a["guise"]:
            orders.append({"type": "guise", "army": a["id"], "as": guise})
        # 攻城方式：能一口氣攻下就強攻，堅城有守軍就包圍
        if goal in border:
            city = cities[goal]
            force = a["siege"] * 1.8
            held = stubborn(city, inside.get(goal, 0), claimed[goal])
            mode = "encircle" if held > 0.5 or (city["defense"] > a["siege"] * 14 and a["food"] > city["stores"] + 6) else (
                "storm" if a["siege"] < city["defense"] <= force * STORM and CATALOG["castles"][city["castle"]]["storm"] <= 0.06 else RAID if city["owner"] != "neutral" and city["defense"] > a["siege"] * 9 else "siege")
            if held > 0.5:                      # 守軍死守，圍攻沒有進展：看坑道、水攻、斷糧哪個快
                mode = wear_down(state, me, a, city, held, gold)
            if mode != a["siege_mode"]:
                orders.append({"type": "siege", "army": a["id"], "mode": mode})
        best_form = MARCH_FORM if a["at_sea"] is False else a["formation"]
        if best_form != a["formation"] and usable(CATALOG["formations"][best_form], me, None):
            orders.append({"type": "formation", "army": a["id"], "formation": best_form})

    # ---- 調略
    asked = max(border, key=lambda c: (persuasion(state, c, armies), c), default=None)
    if gold > 2000 and asked and persuasion(state, asked, armies) >= PERSUADE:
        orders.append({"type": "plot", "city": asked, "act": "persuade"})
        gold -= CATALOG["plots"]["persuade"]["cost"]
    elif PLOT and gold > 1800:
        marks = [c for c in border if cities[c]["visible"] and cities[c]["owner"] != "neutral"]
        if marks:
            c = max(marks, key=lambda c: (me["spies"].get(c, {}).get("inside", False), claimed.get(c, 0) > 0, cities[c]["defense"], c))
            order = {"type": "plot", "city": c, "act": PLOT[day % len(PLOT)]}
            if order["act"] == "forge":         # 偽報：虛報成對方全軍也擋不住的大軍，嫁禍給他的另一個鄰國
                third = sorted({cities[n]["owner"] for n in cities[c]["neighbors"]} - {"me", "neutral", cities[c]["owner"]})
                order.update(men=2500, **({"as": third[0]} if third else {}))
            orders.append(order)
            gold -= 400

    # ---- 組建新軍
    count = len(armies)
    for _ in range(LEVIES):
        camps = [c for c in safe if cities[c]["recruit_left"] - claimed.get(("men", c), 0) >= 120]
        if gold < SAVE or room_left <= 100 or me["rice"] <= me["ration"] * 6 or count >= min(36, 4 + int(len(mine) * CORPS)) or not camps:
            break
        camp = min(camps, key=lambda c: (min((distance[c][b] for b in border), default=0) - 3 * (cities[c]["trait"] in LIKES), c))
        share = SHARES[count % len(SHARES)]
        sample = squads(share, 1000, me, cities[camp])
        cost = sum(s["soldiers"] * price(s) for s in sample) / 1000 if sample else 99
        men = min(cities[camp]["recruit_left"] - claimed.get(("men", camp), 0), int(gold * 0.85 / cost), int(room_left))
        force = squads(share, men, me, cities[camp])
        if men >= 500 and not any(CATALOG["units"][s["unit"]]["effects"].get("army_scout") for s in force):     # 大軍配一隊斥候
            force += squads({"scout": REALM["intel"]["scouts"] / men + 1e-6}, men, me, cities[camp])
        if not force or men < MUSTER:
            break
        orders.append({"type": "raise", "city": camp, "name": ARMY_NAMES[(day + count - len(armies)) % len(ARMY_NAMES)], "formation": "gyorin", "squads": force})
        claimed["men", camp] = claimed.get(("men", camp), 0) + men
        count, gold, room_left = count + 1, gold - int(men * cost), room_left - men
    return orders


# ------------------------------------------------------------------ 遭遇
def engage(state):
    cover = CATALOG["terrain"][state["terrain"]]["cover"] if CATALOG else 0
    ambush = all(a["pace"] == "ambush" for a in state["my_armies"])
    mine = state["my_power"] * (1.25 if ambush and cover >= 0.3 else 1)
    answer = {}
    for f, power in state["powers"].items():
        ratio = mine / max(1, power)
        if state["defending"]:              # 出城就沒有城牆可以倚靠，很有把握才出去
            soaked = 0.3 < (state["city"] or {}).get("dam", 0) < 1      # 堤防快完成了：再等下去就出不了城
            answer[f] = "attack" if ratio >= (0.8 if soaked else max(1.3, BRAVE + 0.3)) else "hold"
        elif state["city"] and state["city"]["owner"] == f:         # 守軍在城內：兵力夠多才強襲，否則圍城慢慢磨
            answer[f] = "attack" if ratio * (1 - state["wall"]) ** 1.3 >= BRAVE else "hold" if ratio > 0.8 else "avoid"
        else:
            answer[f] = "attack" if ratio >= BRAVE else "hold" if ratio > 0.75 else "avoid"
        # 夜襲：把握大的時候，兵力稍少也敢打
        if state["night_chance"].get(f, 0) >= NIGHT and state["terrain"] != "sea" and ratio * (1 - 0.6 * state["wall"]) ** 1.3 >= BRAVE - 0.25:
            answer[f] = "night"
    return answer


# ------------------------------------------------------------------ 會戰
def battle(state):
    mine, foes = state["my_squads"], state["enemy_squads"]
    if not foes:
        return {}
    orders, turn = {}, state["round"]
    if turn >= 2 and state["my_power"] < QUIT * state["enemy_power"] and not state["defending"]:
        # 沒有勝算：前排先留下來殿後，讓其他人離開，下一回合再跟著撤
        guards = sorted((s for s in mine if s["row"] == "front"), key=lambda s: (s["soldiers"], s["id"]))
        if STAND and guards and guards[0]["start_soldiers"] <= 0.3 * sum(s["start_soldiers"] for s in mine) and turn <= 7:
            return {"all": "retreat", guards[0]["id"]: "stand"}
        others = [s for s in mine if s["row"] != "front"]
        if not others or turn >= 7:
            return {"all": "retreat"}
        return {s["id"]: "guard" if s["row"] == "front" else "retreat" for s in mine}
    # 開戰時換上剋制對方的陣形
    if turn == 1 and CATALOG:
        theirs = {}
        for e in foes:
            theirs[e["formation"]] = theirs.get(e["formation"], 0) + e["power"]
        main = max(sorted(theirs), key=theirs.get)
        table = CATALOG["formations"]
        wanted = [FORM[state["terrain"] == "sea"], *[f for f in table if main in table[f]["beats"] and f in FORMS]]
        wanted = [f for f in wanted if f in table and (not table[f]["needs"] or f in KNOWN)]
        if wanted:
            orders["formation"] = wanted[-1]
        # 一騎討：挑武藝比我方差的敵將叫陣
        champion = max(state["my_leaders"], key=lambda g: (g["valor"], g["army"]), default=None)
        prey = [g for g in state["enemy_leaders"] if champion and g["valor"] < champion["valor"]]
        if prey:
            orders["duel"] = max(prey, key=lambda g: (g["level"], g["army"]))["army"]
    if TRUST:                               # 小隊動作交給預設戰術
        return orders
    riders = sum(e["power"] for e in foes if e["mounted"] and e["row"] != "reserve") > 0.25 * state["enemy_power"]
    chargers = any(e["last_order"] == "charge" for e in foes)
    for s in mine:
        if s["row"] == "reserve" or s["reload_left"]:
            continue
        do = None
        if s["weapon_class"] == "polearm" and s["row"] == "front" and (riders and turn <= 2 or chargers and turn % 2):
            do = "guard"
        elif s["ranged"] and turn == 1 and VOLLEY and s["weapon_class"] in ("bow", "gun"):
            do = "volley"
        elif FEINT and turn in (2, 5) and s["kind"] in ("light", "horse", "shadow") and s["row"] == "front" and not s["ranged"] \
                and s["soldiers"] < 0.6 * sum(x["soldiers"] for x in mine):
            do = "feint"
        elif s["unit"] in ("hayauma", "yabusame", "ainu") and (chargers or turn == 1):
            do = "skirmish"
        elif s["morale"] < 0.35 * s["max_morale"] and s["row"] == "rear" and turn > 2:
            do = "rally"
        elif s["stamina"] < 25 and s["row"] == "front" and turn < state["max_rounds"] - 1:
            do = "guard"
        if do:
            orders[s["id"]] = do
    return orders


KNOWN = set()
_command = command


def command(state):
    KNOWN.update(f for f, d in CATALOG["formations"].items() if usable(d, state["me"], None))
    presume(state["cities"])
    return _command(state)
