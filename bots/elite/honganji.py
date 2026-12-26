"""精銳陪練：本願寺流。一揆眾與僧兵不畏死，民心穩固，以人海與鐵砲推進。

由 tools/make_bots.py 產生；可以當作範例閱讀，但要修改請改 tools/ 內的原始檔。
"""

NAME = "本願寺流"
AUTHOR = "精銳陪練"

# ------------------------------------------------------------------ 性格
PEACE = 0.4
TALKS = 4
ENVOYS = 3
GREAT = 0.12
PARITY = 1.0
RENEW = 8
FLEET = 1
SAVE = 800
BOLD = 0.8
BRAVE = 0.9
STORM = 1.0
RAID = 'siege'
AMBUSH = False
VOLLEY = True
FEINT = False
PLOT = ['incite']
PERSUADE = 0.3
NIGHT = 0.75
PATROL = False
STAND = False
BLUFF = False
SNEAK = False
THRIFT = 1200
PAYBACK = 30
GROW = 0.16
BIG = 1500
SPEND = 0.8
MUSTER = 80
LEVIES = 3
CORPS = 0.5
REFIT = 0.4
REMNANT = 0.6
FUSE = 200
SCOUT = 250
RESCUE = 1.1
DOUBT = 0.8
RELIEF = 0.35
COLD = 0.6
GROUND = 1.0
HOLD = 1.0
HONOR = 900
FOCUS = 1.4
RESTLESS = 60
PREDATOR = 1.3
CONTENT = 0
HUNGRY = 0.7
FINALE = 4
PATIENCE = 480
REVENGE = 20
CRUSH = 2.5
WARDS = 3
WEARY = 0.6
WORN = 0.55
QUIT = 0.4
TAX = 88
EASE = 16
LIGHT = 45
STOCK = 45
TRUST = False
LIKES = ['temple', 'granary', 'market']
FORM = ['gyorin', 'gyorin']
FORMS = ['gyorin', 'kakuyoku', 'hoshi', 'ganko', 'hoen']
MARCH_FORM = 'gyorin'
HOME_BUILD = ['paddy', 'market', 'barracks', 'shrine', 'school']
FRONT_BUILD = ['yagura', 'barracks', 'walls', 'granary']
ARMY_NAMES = ['一番隊', '二番隊', '三番隊', '四番隊', '五番隊']
LEADERS = ['beloved', 'steadfast', 'fierce']
DOCTRINE = 'faith'
RESEARCH = ['irrigation', 'spear_wall', 'smithing', 'rakuichi', 'tanegashima', 'kenchi', 'drill', 'hayago', 'masonry', 'medicine', 'sogamae', 'retainers', 'heino', 'volley']
KITS = {              # 每個角色想要的裝備，由好到差；取得不到就用下一套
    "front": [("ikko", "nagae_yari", "haraate", "jindaiko"),
              ("ikko", "yari", "haraate", "jindaiko"),
              ("ashigaru", "nagae_yari", "okegawa", "nobori"),
              ("ashigaru", "nagae_yari", "domaru", "nobori"),
              ("ashigaru", "yari", "domaru", "nobori")],
    "wing": [("sohei", "naginata", "domaru", "nobori")],
    "rear": [("negoro", "tanegashima", "haraate", "none"),
             ("ikko", "tanegashima", "none", "none"),
             ("archer", "daikyu", "haraate", "none"),
             ("archer", "yumi", "none", "none")],
    "siege": [("engineer", "kakeya", "haraate", "hashigo"),
              ("ashigaru", "yari", "haraate", "hashigo")],
    "scout": [("hayauma", "bajo_yari", "none", "none")],
}
OPENING = [
    ('門徒眾', 'beloved', {'front': 0.65, 'rear': 0.35}, 360),
    ('講眾一', None, {'siege': 1}, 120),
    ('講眾二', None, {'siege': 1}, 120),
]
SHARES = [
    {'front': 0.6, 'rear': 0.4},
    {'front': 0.45, 'wing': 0.25, 'rear': 0.3},
    {'front': 0.4, 'rear': 0.3, 'siege': 0.3},
]

# ------------------------------------------------------------------ 共同核心（由 tools/make_bots.py 寫入各陪練檔）
import heapq
import math

CATALOG, RULES, REALM = {}, {}, {}
FULL = {}                                   # 每支部隊的滿編人數
TRACK = {}                                  # 每支敵軍最後的行蹤 {部隊: （日子, 所在或前往的城, 戰力, 國家）}
GOALS = {}                                  # 每支部隊最近一次攻打的目標
OURS = set()                                # 曾經屬於我方的城
MOOD = {"content": False, "land": 0, "since": 0}        # 守成的國家是否已經停止擴張；領地從哪一天起沒有變動
BEATEN = {}                                 # 上次在我方城下打敗這個國家的日子
EMPTY = {}                                  # 上次確定沒有守軍的日子 {城: 日子}
GUESS = {}                                  # 對沒打聽過的城的估計，見 presume()
LANES = {"snow": None, "net": None}         # 上次算好的路網，見 lanes()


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
    chance = rule["chance"] + rule["siege"] * (sum(a["soldiers"] for a in mine) >= RULES["harass"]) + rule["hungry"] * (city["stores"] <= 0) + (me["prestige"] - 50) * REALM["prestige"]["persuade"]
    chance += sum(CATALOG["techs"][t]["effects"].get("persuade", 0) for t in me["techs"])
    chance += CATALOG["doctrines"][me["doctrine"]]["effects"].get("persuade", 0) if me["doctrine"] else 0
    chance += CATALOG["leaders"]["envoy"]["persuade"] * any(a["leader"] and a["leader"]["kind"] == "envoy" for a in armies)
    if city["owner"] != "neutral":
        if city["loyalty"] >= rule["loyalty"]:
            return 0
        rival = state["factions"][city["owner"]]["prestige"]
        chance += (rule["loyalty"] - city["loyalty"]) * 0.01 - (rival - 50) * REALM["prestige"]["persuade"]
    return chance


def spot(army):
    return army["city"] or army["road"]["to"]


def presume(cities):
    """還沒打聽到的城先當作一般的中立城來估算，後面的計算就不必處理 None。"""
    for c, city in cities.items():
        if city["probed"] is not None:          # 連城內的情況都知道
            continue
        if c not in GUESS:                      # （從城外就看得到的, 要進城才知道的）；都只和城格、地形有關，整場不變
            castle, land = CATALOG["castles"][city["castle"]], CATALOG["terrain"][city["terrain"]]
            GUESS[c] = ({"owner": "neutral", "defense": 130 * castle["defense"], "max_defense": 130 * castle["defense"], "dam": 0, "seen": -99},
                        {"recruit": 100, "recruit_left": 0, "loyalty": REALM["loyalty"]["neutral"], "income": 46 * castle["income"],
                         "farm": 34 * castle["farm"] * land["farm"], "stores": castle["stores"], "probed": -99})
        outside, inside = GUESS[c]
        if city["seen"] is None:
            city.update(outside)
        city.update(inside, buildings=[])


# ------------------------------------------------------------------ 守成
def restraint(state, mine):
    """守成的國家（CONTENT 大於 0）城數夠多就停止擴張，落後太多才重新開始。回傳還願意攻打的城；None 表示不設限。"""
    cities, powers, day = state["cities"], state["factions"], state["day"]
    OURS.update(mine)
    for e in state["events"]:                   # 在我方城下吃了敗仗的國家，一陣子內是反擊的對象
        if e["type"] == "battle" and e.get("city") in mine and e["sides"].get("me", {}).get("result") == "win":
            BEATEN.update({f: day for f, side in e["sides"].items() if f != "me" and side["result"] == "lose"})
    nations = 1 + sum(f["alive"] for f in powers.values())
    if len(mine) >= CONTENT * len(cities) / nations:
        MOOD["content"] = True
    elif len(mine) < HUNGRY * len(cities) / nations:        # 落後太多，不擴張就要被併吞了
        MOOD["content"] = False
    if not MOOD["content"] or nations <= FINALE or day > PATIENCE:
        return None
    return {c for c in cities if c in OURS or cities[c]["owner"] in powers and (
        day - BEATEN.get(cities[c]["owner"], -99) <= REVENGE or len(mine) >= CRUSH * powers[cities[c]["owner"]]["cities"])}


# ------------------------------------------------------------------ 外交
def diplomacy(state, mine, friends, wanted):
    """向最強的幾個鄰國提議停戰或同盟，快到期的續約；最弱的鄰國留作進攻的目標；成為大國以後，也不再和弱得多的國家締約。"""
    day, me, cities, powers = state["day"], state["me"], state["cities"], state["factions"]
    around = {cities[n]["owner"] for c in mine for n in cities[c]["neighbors"]} - {"me", "neutral"}
    around = sorted(around, key=lambda f: (powers[f]["cities"], f))
    prey = next((f for f in around if f not in friends), around[0] if around else None)
    if wanted is not None and not any(cities[c]["owner"] == prey for c in wanted):
        prey = None                             # 守成的國家不打算出兵，和誰都願意締約
    bonus = [CATALOG["doctrines"][DOCTRINE]["effects"], *(CATALOG["techs"][t]["effects"] for t in me["techs"])]
    lasting = {f: p["kind"] for f, p in me["pacts"].items() if p["until"] - day > RENEW}       # 還有好一陣子才到期的盟約
    room = {"alliance": REALM["max_pacts"]["alliance"], "truce": REALM["max_pacts"]["truce"] + sum(e.get("truces", 0) for e in bonus)}
    for kind in lasting.values():
        room[kind] -= 1
    orders = []

    def offer(f, kind):
        if f != prey and f not in lasting and room[kind] > 0 and (len(mine) < GREAT * len(cities) or powers[f]["cities"] >= PARITY * len(mine)):
            orders.append({"type": "pact", "to": f, "kind": kind, "days": 60})
            lasting[f] = kind
            room[kind] -= 1
    for f, x in sorted(me["offers"].items(), key=lambda i: (-powers[i[0]]["cities"], i[0])):       # 看得上眼的提議
        if (day + int(f[1:])) % 4 < PEACE * 4:
            offer(f, x["kind"])
    if day % TALKS == len(NAME) % TALKS and len(around) > 1 and PEACE:
        for f in around[::-1][:ENVOYS]:
            offer(f, "alliance" if PEACE > 0.5 and room["alliance"] > 0 else "truce")
    return orders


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


def investments(state, safe, risk):
    """能增加收入的建築各要幾天回本：[（天數, 城, 建築）]，由快到慢。"""
    result, cities = [], state["cities"]
    strength = sum(a["power"] for a in state["my_armies"])
    for c in safe:
        city = cities[c]
        if city["project"] or len(city["buildings"]) >= city["slots"] or city["loyalty"] < 25 or risk(c) > 0.7 * strength:
            continue
        rate = CATALOG["traits"][city["trait"]].get("build", 1) * (1 + CATALOG["doctrines"][DOCTRINE]["effects"].get("build_cost", 0))
        built = [CATALOG["buildings"][b]["effects"] for b in city["buildings"]]
        for b, data in CATALOG["buildings"].items():
            gain = 0                        # 每天多賺多少（多收的米以賣價計算）
            for key, value in (("income", 1), ("farm", REALM["trade"]["sell"])):
                gain += data["effects"].get(key, 0) * city[key] * value / (1 + sum(e.get(key, 0) for e in built))
            ready = (city["port"] or not data.get("port")) and set(data.get("needs", [])) <= set(state["me"]["techs"])
            if gain > 0 and ready and b not in city["buildings"]:
                result.append((data["days"] + data["cost"] * rate / gain, c, b))
    return sorted(result)


def fortify(state, safe, border, gold, orders):
    """替前線城池蓋防備用的建築，回傳剩下的錢。"""
    cities, techs = state["cities"], set(state["me"]["techs"])
    for c in sorted(safe, key=lambda c: (-cities[c]["income"], c)):
        city = cities[c]
        if city["project"] or len(city["buildings"]) >= city["slots"] or city["loyalty"] < 25 or not any(n in border for n in city["neighbors"]):
            continue
        todo = [b for b in FRONT_BUILD if b not in city["buildings"] and set(CATALOG["buildings"][b].get("needs", [])) <= techs]
        if len(set(FRONT_BUILD) & set(city["buildings"])) < WARDS and todo and gold > CATALOG["buildings"][todo[0]]["cost"] + 300:
            orders.append({"type": "build", "city": c, "building": todo[0]})
            city["project"] = {"building": todo[0]}
            gold -= CATALOG["buildings"][todo[0]]["cost"]
    return gold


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


# ------------------------------------------------------------------ 用兵
def scouts(army):
    """部隊裡有沒有足夠的斥候。"""
    return sum(s["soldiers"] for s in army["squads"] if CATALOG["units"][s["unit"]]["effects"].get("army_scout")) >= REALM["intel"]["scouts"]


def lanes(state):
    """每座城通往鄰城的路 {城: [（鄰城, 海路的天數，陸路為 0, 計入積雪的陸路路程）]}；所有部隊共用，積雪改變時才重算。"""
    if LANES["snow"] != state["snow"]:
        cities, sail = state["cities"], REALM["sea_speed"]
        drag = {c: 1 + 0.06 * state["snow"][city["region"]] for c, city in cities.items()}
        LANES.update(snow=state["snow"], net={c: [
            (n, length / sail, 0) if city["roads"][n] == "sea" else (n, 0, length * 1.08 * drag[n]) for n, length in city["neighbors"].items()]
            for c, city in cities.items()})
    return LANES["net"]


def reach(net, a, danger, open_road, goals):
    """部隊走到 goals 裡每座城要幾天 {城: （天數, 前一座城, 渡海人次費）}：避開有大軍擋路的城，途經別人的城要停一晚。

    net 是 lanes() 的結果。goals 都算出來就停，所以其他的城可能沒有列出，或不是最短的天數。
    """
    speed, legs = max(1, a["speed"]) / (1.5 if a["pace"] == "forced" else 1), {}
    fee, brave, ceil, push, pop = a["soldiers"] * REALM["hire"], 0.6 * a["power"], math.ceil, heapq.heappush, heapq.heappop
    if a["city"]:
        todo, legs = [(0.0, a["city"])], {a["city"]: (0.0, None, 0)}
    else:
        road, sail = a["road"], a["road"]["kind"] == "sea"
        pace, todo = REALM["sea_speed"] if sail else speed, []
        for c, rest in ((road["to"], road["length"] - road["done"]), (road["from"], road["done"])):
            legs[c] = rest / pace, None, 0
            todo.append((rest / pace, c))
        heapq.heapify(todo)
    done, left = set(), len(goals)
    while todo:
        time, c = pop(todo)
        if c in done:
            continue
        done.add(c)
        if c in goals:
            left -= 1
            if not left:
                break
        cost = legs[c][2]
        if time and c not in open_road:
            time = ceil(time - 0.05) + (9 if danger.get(c, 0) > brave else 0)
        for n, sail, length in net[c]:
            if n in done:
                continue
            there = time + (sail or length / speed)
            if n not in legs or there < legs[n][0] - 1e-9:
                legs[n] = there, c, cost + fee if sail else cost
                push(todo, (there, n))
    return legs


def waypoint(state, legs, start, goal):
    """要避開最短路線時，先走到兩條路線還一致的地方。"""
    path, cities, distance = [goal], state["cities"], state["distance"]
    while legs[path[-1]][1]:
        path.append(legs[path[-1]][1])
    path.reverse()
    if path[0] != start or len(path) < 2:
        return goal
    total, best = 0, path[1]
    for a, b in zip(path, path[1:]):
        total += cities[a]["neighbors"][b]
        if total > distance[start][b] + 1e-6:
            break
        best = b
    return best


def deploy(state, armies, mine, border, danger, inside, unknown, friends, gold, wanted):
    """決定每支部隊的去處。回傳（{部隊: （目的地, 行軍方式, 路線）}, {攻打的城: 合計攻城力}, 扣掉船資後剩下的錢）。

    依序處理：撤退與休整 → 救援 → 進攻 → 其餘的部隊到前線待命。
    救援與進攻都先估計需要多少戰力，再由最近的幾支部隊湊齊；先到的在鄰城等，全隊同一天抵達。
    """
    cities, day = state["cities"], state["day"]
    plan, crew, free = {}, {}, {a["id"]: a for a in armies}
    mean = sum(a["power"] for a in armies) / max(1, len(armies))
    held, rams = {}, {}                     # 我方在每座城的戰力與攻城力
    for a in armies:
        held[spot(a)] = held.get(spot(a), 0) + a["power"]
        rams[spot(a)] = rams.get(spot(a), 0) + a["siege"]
    purse = [gold - 200]                    # 還付得起的船資
    open_road = {c for c in cities if cities[c]["owner"] == "me" or cities[c]["owner"] in friends}
    open_road -= {c for c in open_road if inside.get(c)}
    net, goals = lanes(state), border.union(mine)
    legs = {a["id"]: reach(net, a, danger, open_road, goals) for a in armies}
    ferry = sum(CATALOG["ships"][s]["crew"] * n for s, n in state["me"]["ships"].items()) * REALM["hire"]

    def march(a, goal):
        return legs[a["id"]][goal][0]

    def fare(a, goal):
        return max(0, legs[a["id"]][goal][2] - ferry)

    def reachable(a, goal):
        return goal in legs[a["id"]] and fare(a, goal) <= max(0, purse[0])

    def go(a, goal, pace="normal"):
        purse[0] -= fare(a, goal)
        plan[a["id"]] = waypoint(state, legs[a["id"]], a["city"], goal) if a["city"] else goal, pace, "any"
        free.pop(a["id"], None)

    def shelter(a):
        return min(mine, key=lambda c: (march(a, c) + 4 * (danger.get(c, 0) > a["power"]), c))

    # 1. 兵糧將盡、士氣低落或殘破的部隊回城
    for a in armies:
        here, back = a["city"], shelter(a)
        morale = sum(s["morale"] * s["soldiers"] for s in a["squads"]) / max(1, sum(s["max_morale"] * s["soldiers"] for s in a["squads"]))
        if here in border and not inside.get(here) and danger.get(here, 0) < held[here] and cities[here]["defense"] <= rams[here] * (a["food"] - 0.5):
            continue                        # 兵糧吃完以前就能攻下，不必回頭
        if here not in mine and a["food"] <= march(a, back) * 1.2 + 1:
            go(a, back)
        elif morale < WEARY or a["soldiers"] < FULL[a["id"]] * WORN:
            go(a, here if here in mine and danger.get(here, 0) < 1.5 * held.get(here, 0) else back)

    def gather(goal, need, most, wall=0):
        """由最近的部隊湊到 need 的戰力，而且要在兵糧吃完以前攻破 wall 的城防；湊不到回傳 None。"""
        near = sorted((a for a in free.values() if reachable(a, goal)), key=lambda a: (march(a, goal), a["id"]))
        team, total = [], 0

        def stay(a):                        # 抵達之後，兵糧還能撐幾天
            return (a["max_food"] if a["city"] in mine else a["food"]) - 1.1 * march(a, goal)

        def lacking(team):
            return wall and sum(a["siege"] for a in team) * min((stay(a) for a in team), default=0) < wall

        for a in near:
            if march(a, goal) > most:
                break
            if stay(a) < 2 and lacking([a]):
                continue
            team.append(a)
            total += a["power"]
            if total >= need and not lacking(team):
                while len(team) > 1 and total - team[0]["power"] >= need and not lacking(team[1:]):     # 前面的小隊其實不必去
                    total -= team.pop(0)["power"]
                return team
        return None

    def send(team, goal, pace="normal"):
        """全隊同一天抵達：離得近的先到鄰近的我方城裡等。"""
        last = max(math.ceil(march(a, goal) - 0.05) for a in team)
        doors = [n for n in mine if n in cities[goal]["neighbors"] and danger.get(n, 0) <= 0.5 * sum(a["power"] for a in team)]
        for a in team:
            if a["city"] != goal and math.ceil(march(a, goal) - 0.05) < last and doors:
                door = min(doors, key=lambda c: (march(a, c), c))
                go(a, a["city"] if a["city"] in doors else door)
            else:
                go(a, goal, pace)

    # 2. 救援：正被攻打、或敵軍正在路上的城
    alarms = [c for c in mine if danger.get(c, 0) > 0]
    for c in sorted(alarms, key=lambda c: (-cities[c]["income"], c)):
        team = gather(c, danger[c] * RESCUE, 5)
        if team:
            far = max(march(a, c) for a in team)
            send(team, c, "forced" if far > 1.1 else "normal")
        else:                               # 救不了：人少就先撤走，保住兵力
            for a in [a for a in free.values() if a["city"] == c]:
                if danger[c] > held.get(c, 0) * 2.2:
                    others = [m for m in mine if m != c and danger.get(m, 0) < a["power"]]
                    if others:
                        go(a, min(others, key=lambda m: (march(a, m), m)))
                else:
                    go(a, c)

    threat = {c: sum(inside.get(n, 0) for n in cities[c]["neighbors"] if n in border) for c in mine}       # 鄰近敵城裡的大軍

    def bared(team, goal):
        """這些部隊離開後，擋不住鄰近敵軍的我方城池每天共有多少收入。"""
        gone, loss = {}, 0
        for a in team:
            gone[spot(a)] = gone.get(spot(a), 0) + a["power"]
        for c in mine:
            if threat[c] and goal not in cities[c]["neighbors"]:
                near = [c, *(n for n in cities[c]["neighbors"] if n in mine)]
                now = sum(held.get(n, 0) for n in near)
                if now >= 0.6 * threat[c] > now - sum(gone.get(n, 0) for n in near):
                    loss += cities[c]["income"]
        return loss

    # 3. 進攻：每次挑最划算的目標，派足夠的部隊去
    alive = state["factions"]
    rivals = {cities[c]["owner"] for c in border} - {"neutral"}
    prey = min(rivals, key=lambda f: (alive[f]["cities"], f), default=None)
    todo = set(border) if wanted is None else border & wanted
    if MOOD["land"] != sorted(mine):
        MOOD.update(land=sorted(mine), since=day)
    daring = min(3, 1 + max(0, day - MOOD["since"] - RESTLESS) / 60)        # 僵持太久就放手一搏，圍城斷糧
    while free and todo:
        best = None
        for c in todo:
            city = cities[c]
            wall = CATALOG["castles"][city["castle"]]["wall"] * city["defense"] / max(1, city["max_defense"])
            guard = danger.get(c, 0)
            if c in unknown and not any(a["city"] == c for a in armies):      # 不知虛實：先當作有人
                guard = max(guard, DOUBT * mean)
            around = sum(danger.get(n, 0) for n in city["neighbors"]) * (0.5 if city["owner"] == "neutral" else 1)
            need = max(1, guard * BRAVE * 1.1 / (1 - wall) ** 1.3 * 0.8 / BOLD + RELIEF * around) / daring
            team = gather(c, need, 9, max(1, city["defense"]))
            if not team:
                continue
            power, siege = sum(a["power"] for a in team), sum(a["siege"] for a in team)
            time = max(march(a, c) for a in team) + max(1, city["defense"] / max(1, siege)) + 1.5
            worth = city["income"] + 0.4 * city["farm"] + 25 * (city["trait"] in LIKES or city["castle"] in LIKES)
            if state["temperature"][city["region"]] < RULES["cold"]["below"] - 1:
                worth *= COLD
            if city["owner"] != "neutral":
                worth *= PREDATOR * (FOCUS if city["owner"] == prey else 1)
            worth -= HOLD * bared(team, c)                                      # 大軍一走，可能被乘虛而入的城
            if any(GOALS.get(a["id"]) == c for a in team):                      # 不要天天改變主意
                worth *= 1.25
            score = worth / time / (power / mean + 0.3) ** 0.7
            if best is None or score > best[0] or score == best[0] and c < best[1]:
                best = score, c, team
        if not best:
            break
        _, c, team = best
        todo.discard(c)
        crew[c] = sum(a["siege"] for a in team)
        for a in team:
            GOALS[a["id"]] = c
        send(team, c)

    # 4. 其餘的部隊：到最需要防備的前線城池待命，後方太遠的就近鎮守
    front = {c: 1 + sum(danger.get(n, 0) + mean * 0.3 * (cities[n]["owner"] != "neutral")
                        for n in cities[c]["neighbors"] if n in border) for c in mine}
    posted = {}
    for goal, _, _ in plan.values():
        posted[goal] = 1
    for a in sorted(free.values(), key=lambda a: (-a["power"], a["id"])):
        spots = [c for c in mine if reachable(a, c)] or mine
        c = max(spots, key=lambda c: (front[c] / (mean + posted.get(c, 0)) / (2 + march(a, c)), c))
        posted[c] = posted.get(c, 0) + a["power"]
        go(a, c)
    return plan, crew, purse[0] + 200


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
    border = {n for c in mine for n in cities[c]["neighbors"] if cities[n]["owner"] != "me" and cities[n]["owner"] not in friends}

    wanted = restraint(state, mine) if CONTENT else None

    def risk(city):
        """這座城附近的敵軍戰力。"""
        return danger.get(city, 0) + 0.5 * sum(danger.get(n, 0) for n in cities[city]["neighbors"])

    fed = sum(cities[c]["farm"] for c in mine) / RULES["ration"]        # 領地的米長期養得起的兵力
    room_left = fed * 1.1 + me["rice"] / 60 - me["soldiers"]

    # ---- 內政
    loyal = sum(cities[c]["loyalty"] for c in mine) / len(mine)
    rate = "heavy" if loyal > TAX else "light" if loyal < LIGHT else "normal" if me["tax"] != "heavy" or loyal < TAX - EASE else "heavy"
    if rate != me["tax"]:
        orders.append({"type": "tax", "rate": rate})
    need = me["ration"] * 12
    if me["rice"] < need and gold > 300:
        amount = min(int(need - me["rice"]), int(gold * 0.4 / 1.3), 1500)
        if amount > 0:
            orders.append({"type": "trade", "rice": amount})
            gold -= int(amount * 1.3) + 1
    elif me["rice"] > me["ration"] * STOCK + 600:       # 吃不完的米換成軍資
        amount = min(int(me["rice"] - me["ration"] * STOCK - 400), REALM["trade"]["daily"])
        orders.append({"type": "trade", "rice": -amount})
        gold += int(amount * REALM["trade"]["sell"])
    safe = [c for c in mine if not inside.get(c)]
    if wanted is not None:                                              # 守成：前線城池先築防備，再談收入
        gold = fortify(state, safe, border, gold, orders)
    for days, c, b in investments(state, safe, risk):                   # 回本快的建築優先
        data = CATALOG["buildings"][b]
        if days < PAYBACK and gold > data["cost"] + 100 and not cities[c]["project"]:
            orders.append({"type": "build", "city": c, "building": b})
            cities[c]["project"] = {"building": b}
            gold -= data["cost"]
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

    # ---- 外交
    if len(state["factions"]) > 2:
        orders += diplomacy(state, mine, friends, wanted)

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

    # ---- 部隊：先整補，再由 deploy() 決定每支部隊的去處
    armies = sorted(state["my_armies"], key=lambda a: (-a["power"], a["id"]))
    claimed, leaders, merged = {}, me["leaders"], set()
    pending = {o["order"].get("army") or o["order"].get("squad", "").rpartition("-")[0] for o in me["couriers"]
               if o["order"]["type"] in ("reinforce", "equip", "appoint", "recruit")}      # 補給的軍令還在路上，不重複下令
    vacant = [c for c in border if cities[c]["owner"] == "neutral" and not risk(c)]
    for a in armies:
        FULL[a["id"]] = max(FULL.get(a["id"], 0), a["soldiers"])
        here = a["city"]
        if a["retreating"] or here not in safe or a["id"] in pending:
            continue
        if gold > SAVE:                     # 換裝
            for s in a["squads"]:
                better = upgrade(s, me, cities[here])
                if better and better[1] * s["soldiers"] < gold * REFIT:
                    orders.append({"type": "equip", "squad": s["id"], **better[0]})
                    gold -= better[1] * s["soldiers"]
                    s.update(better[0])
        left = cities[here]["recruit_left"] - claimed.get(("men", here), 0)
        eyes = kit("scout", me, cities[here])
        if SCOUT and eyes and not scouts(a) and a["soldiers"] >= SCOUT and len(a["squads"]) < 12 and left >= 40 and gold > 40 * price(eyes) + 300:
            orders.append({"type": "recruit", "army": a["id"], "squad": dict(eyes, soldiers=40)})      # 沒有斥候的部隊補一隊早馬
            gold -= 40 * price(eyes)
            left -= 40
            claimed["men", here] = claimed.get(("men", here), 0) + 40
        if gold > 400:                      # 補員
            weak = FULL[a["id"]] - a["soldiers"]
            grow = int(a["soldiers"] * GROW) if gold > SAVE and a["soldiers"] < BIG + 40 * len(mine) else 0      # 一支部隊太大，就只能顧到一個地方
            amount = int(min(max(weak, grow), left, gold * SPEND / 12, room_left))
            if amount >= 10:
                for s in a["squads"]:
                    part = int(amount * s["soldiers"] / a["soldiers"])
                    items = [CATALOG[t][s[k]] for t, k in (("units", "unit"), ("weapons", "weapon"), ("armors", "armor"), ("gears", "gear"))]
                    if part > 0 and all(usable(i, me, cities[here]) for i in items):
                        orders.append({"type": "reinforce", "squad": s["id"], "soldiers": part})
                        gold -= part * s["price"]
                        room_left -= part
                        claimed["men", here] = claimed.get(("men", here), 0) + part
        if not a["leader"] and leaders < me["max_leaders"] and gold > HONOR and a["soldiers"] >= 200:
            orders.append({"type": "appoint", "army": a["id"], "leader": LEADERS[leaders % len(LEADERS)]})
            leaders, gold = leaders + 1, gold - 400
        broken = a["power"] < 50 or a["soldiers"] < FULL[a["id"]] * REMNANT
        if a["power"] < FUSE and (broken or not vacant):        # 合併殘部；附近沒有空城可取時，小隊也併入大軍
            host = next((b for b in armies if b["city"] == here and b["power"] > a["power"] and b["id"] not in merged and not b["retreating"]), None)
            if host and len(host["squads"]) + len(a["squads"]) <= 12:
                orders.append({"type": "merge", "army": a["id"], "to": host["id"]})
                merged.add(a["id"])
    active = [a for a in armies if a["id"] not in merged and not a["retreating"]]
    plan, crew, gold = deploy(state, active, mine, border, danger, inside, unknown, friends, gold, wanted)
    for a in active:
        here, at, power = a["city"], spot(a), a["power"]
        home = here in safe
        goal, pace, route = plan[a["id"]]
        claimed[goal] = claimed.get(goal, 0) + power
        if goal == here:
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
        if goal != (a["destination"] or here) or route != a["route"] and goal != here:      # 目的地沒變就不必再派使番
            orders.append({"type": "move", "army": a["id"], "to": goal, "route": route})
        if pace != a["pace"]:
            orders.append({"type": "pace", "army": a["id"], "pace": pace})
        # 虛實：救援時多立旗幟嚇退敵軍，進攻時隱藏兵力
        guise = "large" if BLUFF and goal != here and goal in mine and power < risk(goal) else "small" if SNEAK and goal in border and cities[goal]["owner"] != "neutral" else "true"
        if guise != a["guise"]:
            orders.append({"type": "guise", "army": a["id"], "as": guise})
        # 攻城方式：能一口氣攻下就強攻，堅城有守軍就包圍
        if goal in border:
            city = cities[goal]
            team = crew.get(goal, a["siege"])           # 一起攻這座城的部隊合計的攻城力
            held = stubborn(city, inside.get(goal, 0), claimed.get(goal, power))
            mode = "encircle" if a["soldiers"] >= RULES["harass"] and (held > 0.5 or (city["defense"] > team * 14 and a["food"] > city["stores"] + 6)) else (
                "storm" if team < city["defense"] <= team * 1.8 * STORM and CATALOG["castles"][city["castle"]]["storm"] <= 0.06 else RAID if city["owner"] != "neutral" and city["defense"] > team * 9 else "siege")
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
def clout(armies, terrain, weather):
    """把地形與天候算進去的戰力：騎馬在山林、弓砲在雨中都要打折。"""
    mods = [CATALOG["terrain"][terrain]["mods"], CATALOG["weather"][weather]["mods"]]
    total = 0
    for a in armies:
        if not a["squads"]:
            total += a["power"]
        for s in a["squads"]:
            edge = 1
            for table in mods:
                edge *= table.get("horse", 1) if s["mounted"] else table.get(s["kind"], 1)
                edge *= table.get(s["weapon_class"], 1) if s["ranged"] else 1
            total += s["power"] * edge ** GROUND
    return total


def engage(state):
    cover = CATALOG["terrain"][state["terrain"]]["cover"] if CATALOG else 0
    ambush = all(a["pace"] == "ambush" for a in state["my_armies"])
    mine, theirs = state["my_power"] * (1.25 if ambush and cover >= 0.3 else 1), dict(state["powers"])
    if CATALOG:
        mine *= clout(state["my_armies"], state["terrain"], state["local_weather"]) / max(1, state["my_power"])
        for f in theirs:
            theirs[f] = clout([a for a in state["enemy_armies"] if a["faction"] == f], state["terrain"], state["local_weather"])
    answer = {}
    for f, power in theirs.items():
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
            return {s["id"]: "stand" if s is guards[0] else "retreat" for s in mine if not s["vowed"]}
        others = [s for s in mine if s["row"] != "front"]
        if not others or turn >= 7:
            return {s["id"]: "retreat" for s in mine if not s["vowed"]}
        return {s["id"]: "guard" if s["row"] == "front" else "retreat" for s in mine if not s["vowed"]}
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
