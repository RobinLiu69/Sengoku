"""陪練「騎馬」：高速騎馬軍團專挑沒人防守的城，遇到長槍陣就繞開；步兵隊負責拆城。"""
NAME = "風林火山"
AUTHOR = "陪練"

RIDER = {"unit": "cavalry", "weapon": "bajo_yari", "armor": "domaru", "gear": "nobori", "row": "front"}
SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "hashigo", "row": "front"}


def men(spec, soldiers):
    return dict(spec, soldiers=int(soldiers))


def build(info):
    return {"armies": [
        {"name": "赤備", "formation": "hoshi", "squads": [men(RIDER, 160)]},
        {"name": "別働", "formation": "hoshi", "squads": [men(RIDER, 80)]},
        {"name": "足輕隊", "formation": "gyorin", "squads": [men(SPEAR, 170)]},
        {"name": "足輕組", "formation": "gyorin", "squads": [men(SPEAR, 170)]},
    ]}


def where(army):
    return army["city"] or army["road"]["to"]


def danger(army):
    """敵軍對騎馬隊的威脅：長柄兵加倍計算。"""
    return sum(s["power"] * (1.5 if s["weapon_class"] == "polearm" and not s["mounted"] else 0.8) for s in army["squads"])


def command(state):
    cities, dist = state["cities"], state["distance"]
    gold, orders = state["me"]["gold"], []
    if state["me"]["upkeep"] > 0.85 * state["me"]["income"]:
        gold = max(0, gold - 20 * state["me"]["upkeep"])       # 軍餉吃緊時只動用多餘的存款
    mine = [c for c in cities.values() if c["owner"] == "me"]
    guard, fear = {}, {}
    for a in state["enemy_armies"]:
        guard[where(a)] = guard.get(where(a), 0) + a["power"]
        fear[where(a)] = fear.get(where(a), 0) + danger(a)
    border = {n for c in mine for n in c["neighbors"] if cities[n]["owner"] != "me"}

    armies, stacked = [], {}
    total = sum(x["power"] for x in state["my_armies"])
    for a in sorted(state["my_armies"], key=lambda a: -a["power"]):
        kind = (a["city"], a["squads"][0]["mounted"])          # 騎兵只和騎兵合併，保持速度
        base = stacked.get(kind)
        if a["city"] and base and base["power"] + a["power"] < 400 + 0.3 * total:
            orders.append({"type": "merge", "army": a["id"], "to": base["id"]})
            base["power"] += a["power"]
        else:
            stacked[kind] = a
            armies.append(a)

    claimed = {}
    for a in armies:
        if a["retreating"]:
            continue
        here, spot = a["city"], where(a)
        own = here and cities[here]["owner"] == "me"
        riders = a["squads"][0]["mounted"]
        threat = fear if riders else guard
        if own and gold > 500:
            for s in a["squads"]:
                n = min(cities[here]["recruit_left"] // len(a["squads"]), int(gold / s["price"]))
                if n >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": n})
                    gold -= n * s["price"]

        def score(cid):
            c = cities[cid]
            days = dist[spot][cid] / a["speed"] + c["defense"] / max(1, a["siege"])
            bonus = 1.3 if c["owner"] != "neutral" else 1.0    # 越過邊境打擊敵人的收入
            return bonus * c["income"] / (2 + days) / (1 + claimed.get(cid, 0))
        alarms = [c["id"] for c in mine if 0 < threat.get(c["id"], 0) < a["power"] * 1.1 and dist[spot][c["id"]] <= 20]
        goals = [n for n in border if threat.get(n, 0) * 1.15 < a["power"]]
        if a["food"] <= 3 and not own:
            target = min((c["id"] for c in mine), key=lambda c: dist[spot][c], default=spot)
        elif here and not own and threat.get(here, 0) < a["power"]:
            target = here
        elif alarms:
            target = min(alarms, key=lambda c: dist[spot][c])
        elif goals:
            target = max(sorted(goals), key=score)
        else:
            target = min((c["id"] for c in mine if set(c["neighbors"]) & border), key=lambda c: dist[spot][c], default=spot)
        claimed[target] = claimed.get(target, 0) + 1
        orders.append({"type": "move", "army": a["id"], "to": target})

    front = sorted((c for c in mine if c["recruit_left"] >= 60 and not guard.get(c["id"])),
                   key=lambda c: (c["trait"] != "horse", min((dist[c["id"]][n] for n in border), default=0)))
    riders = sum(s["soldiers"] for a in state["my_armies"] for s in a["squads"] if s["mounted"])
    spec, price = (RIDER, 23) if riders * 2 < state["me"]["soldiers"] else (SPEAR, 13)
    for c in front[:3]:
        n = min(c["recruit_left"], gold // price)
        if n < 50 or len(armies) > 30:
            break
        orders.append({"type": "raise", "city": c["id"], "name": "後備", "formation": "hoshi" if spec is RIDER else "gyorin",
                       "squads": [men(spec, n)]})
        gold -= n * price
    return orders


def engage(state):
    answer = {}
    for rival, power in state["powers"].items():
        foes = [s for a in state["enemy_armies"] if a["faction"] == rival for s in a["squads"]]
        spears = sum(s["soldiers"] for s in foes if s["weapon_class"] == "polearm" and not s["mounted"])
        ratio = state["my_power"] / max(1, power)
        need = 0.85 + 0.35 * spears / max(1, sum(s["soldiers"] for s in foes))
        answer[rival] = "attack" if ratio >= need else "hold" if state["defending"] and ratio > 0.6 else "avoid"
    return answer


def battle(state):
    if state["round"] > 2 and state["my_power"] < 0.4 * state["enemy_power"]:
        return {"all": "retreat"}
    orders = {}
    soft = [e for e in state["enemy_squads"] if e["weapon_class"] != "polearm"]
    rear = [e for e in soft if e["row"] == "rear"]
    front = [e for e in soft if e["row"] == "front"]
    for s in state["my_squads"]:
        if not s["mounted"]:
            continue
        if front and not s["charged"]:
            orders[s["id"]] = {"do": "charge", "target": max(front, key=lambda e: e["soldiers"])["id"]}
        elif rear:
            orders[s["id"]] = {"do": "flank", "target": max(rear, key=lambda e: e["power"])["id"]}
    return orders
