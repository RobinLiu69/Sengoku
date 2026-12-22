"""陪練「籠城」：邊境城池各有守軍，存夠優勢才推進；很難攻下，但擴張較慢。"""
NAME = "金城湯池"
AUTHOR = "陪練"

SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "none", "row": "front"}
BOW = {"unit": "archer", "weapon": "daikyu", "armor": "none", "gear": "none", "row": "rear"}
LADDER = {"unit": "ashigaru", "weapon": "yari", "armor": "haraate", "gear": "hashigo", "row": "front"}


def men(spec, soldiers):
    return dict(spec, soldiers=int(soldiers))


def mixed(soldiers):
    return [men(SPEAR, soldiers * 0.6), men(BOW, soldiers * 0.4)]


def build(info):
    return {"armies": [
        {"name": "本陣", "formation": "hoen", "squads": mixed(360)},
        {"name": "北組", "formation": "gyorin", "squads": [men(LADDER, 170)]},
        {"name": "南組", "formation": "gyorin", "squads": [men(LADDER, 170)]},
    ]}


def where(army):
    return army["city"] or army["road"]["to"]


def command(state):
    cities, dist = state["cities"], state["distance"]
    gold, orders = state["me"]["gold"], []
    if state["me"]["upkeep"] > 0.85 * state["me"]["income"]:
        gold = max(0, gold - 20 * state["me"]["upkeep"])       # 軍餉吃緊時只動用多餘的存款
    mine = [c for c in cities.values() if c["owner"] == "me"]
    guard = {}
    for a in state["enemy_armies"]:
        guard[where(a)] = guard.get(where(a), 0) + a["power"]
    border = {n for c in mine for n in c["neighbors"] if cities[n]["owner"] != "me"}
    walls = [c for c in mine if any(cities[n]["owner"] not in ("me", "neutral") for n in c["neighbors"])]

    # 威脅值：城內與鄰城看得到的敵軍
    def menace(c):
        return guard.get(c["id"], 0) + 0.6 * sum(guard.get(n, 0) for n in c["neighbors"])
    held = {}
    for a in state["my_armies"]:
        held[where(a)] = held.get(where(a), 0) + a["power"]

    stacked, armies = {}, []
    total = sum(x["power"] for x in state["my_armies"])
    for a in sorted(state["my_armies"], key=lambda a: -a["power"]):
        base = stacked.get(a["city"])
        if a["city"] and base and base["power"] + a["power"] < 300 + 0.3 * total:
            orders.append({"type": "merge", "army": a["id"], "to": base["id"]})
            base["power"] += a["power"]
        else:
            stacked[a["city"]] = a
            armies.append(a)

    claimed = {}
    for a in armies:
        if a["retreating"]:
            continue
        here, spot = a["city"], where(a)
        own = here and cities[here]["owner"] == "me"
        if own and gold > 300:
            for s in a["squads"]:
                n = min(cities[here]["recruit_left"] // len(a["squads"]), int(gold / s["price"]))
                if n >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": n})
                    gold -= n * s["price"]

        def score(cid):
            c = cities[cid]
            days = dist[spot][cid] / a["speed"] + c["defense"] / max(1, a["siege"])
            return c["income"] / (2 + days) / (1 + claimed.get(cid, 0))
        alarms = [c for c in mine if 0 < guard.get(c["id"], 0) < a["power"] * 1.4 and dist[spot][c["id"]] <= 14]
        margin = 1.5
        goals = [n for n in border if guard.get(n, 0) * margin < a["power"]]
        if a["food"] <= 3 and not own:
            target = min((c["id"] for c in mine), key=lambda c: dist[spot][c], default=spot)
        elif here and not own and guard.get(here, 0) < a["power"]:
            target = here
        elif alarms:
            target = min(alarms, key=lambda c: dist[spot][c["id"]])["id"]
        elif own and menace(cities[here]) > 0.8 * (held.get(here, 0) - a["power"]) and menace(cities[here]) > 0.5 * a["power"]:
            target = here                       # 這座城需要我守著
        elif goals:
            target = max(sorted(goals), key=score)
        else:
            weak = sorted(walls, key=lambda c: held.get(c["id"], 0) - menace(c))
            target = weak[0]["id"] if weak else spot
        claimed[target] = claimed.get(target, 0) + 1
        orders.append({"type": "move", "army": a["id"], "to": target})

    # 在最缺守軍的邊境城徵兵
    camps = sorted((c for c in (walls or mine) if c["recruit_left"] >= 60 and not guard.get(c["id"])),
                   key=lambda c: held.get(c["id"], 0) - menace(c))
    for c in camps[:3]:
        n = min(c["recruit_left"], gold // 13)
        if n < 60 or len(armies) > 30:
            break
        orders.append({"type": "raise", "city": c["id"], "name": "番眾", "formation": "gyorin", "squads": mixed(n)})
        gold -= n * 13
    return orders


def engage(state):
    answer = {}
    for rival, power in state["powers"].items():
        ratio = state["my_power"] / max(1, power)
        if state["defending"]:
            answer[rival] = "attack" if ratio > 1.0 else "hold"
        else:
            answer[rival] = "attack" if ratio > 1.1 else "hold" if ratio > 0.8 else "avoid"
    return answer
