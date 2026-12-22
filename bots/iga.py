"""陪練「忍者」：多支隱密小隊潛入敵後，避開守軍，專打空城；另有一支主力守住根據地。"""
NAME = "伊賀眾"
AUTHOR = "陪練"

NINJA = {"unit": "ninja", "weapon": "shuriken", "armor": "none", "gear": "kemuridama", "row": "front"}
SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "nobori", "row": "front"}
BOW = {"unit": "archer", "weapon": "yumi", "armor": "none", "gear": "none", "row": "rear"}


def men(spec, soldiers):
    return dict(spec, soldiers=int(soldiers))


def build(info):
    return {"armies": [{"name": f"忍{i}番", "formation": "gyorin", "squads": [men(NINJA, 110)]} for i in (1, 2, 3)]
            + [{"name": "地侍", "formation": "gyorin", "squads": [men(SPEAR, 200), men(BOW, 150)]}]}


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
    near = border | {n for b in border for n in cities[b]["neighbors"] if cities[n]["owner"] != "me"}

    shadow, field, stacked = [], [], {}
    total = sum(x["power"] for x in state["my_armies"])
    for a in sorted(state["my_armies"], key=lambda a: -a["power"]):
        ninja = a["squads"][0]["unit"] == "ninja"
        base = stacked.get((a["city"], ninja))
        room = (150 if ninja else 400) + (0.08 if ninja else 0.35) * total
        if a["city"] and base and base["power"] + a["power"] < room:
            orders.append({"type": "merge", "army": a["id"], "to": base["id"]})
            base["power"] += a["power"]
        else:
            stacked[(a["city"], ninja)] = a
            (shadow if ninja else field).append(a)

    claimed = {}
    for a in shadow + field:
        if a["retreating"]:
            continue
        here, spot, ninja = a["city"], where(a), a in shadow
        own = here and cities[here]["owner"] == "me"
        if own and gold > 400:
            for s in a["squads"]:
                n = min(cities[here]["recruit_left"] // len(a["squads"]), int(gold / s["price"]))
                if n >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": n})
                    gold -= n * s["price"]

        def score(cid):
            c = cities[cid]
            days = dist[spot][cid] / a["speed"] + c["defense"] / max(1, a["siege"])
            return c["income"] / (2 + days) / (1 + 2 * claimed.get(cid, 0))
        alarms = [c["id"] for c in mine if 0 < guard.get(c["id"], 0) < a["power"] * 1.1 and dist[spot][c["id"]] <= 14]
        if ninja:
            goals = [n for n in near if not guard.get(n) or guard[n] * 2 < a["power"]]
        else:
            goals = [n for n in border if guard.get(n, 0) * 1.15 < a["power"]]
        if a["food"] <= 3 and not own:
            target = min((c["id"] for c in mine), key=lambda c: dist[spot][c], default=spot)
        elif here and not own and guard.get(here, 0) < a["power"] * (0.4 if ninja else 1):
            target = here
        elif alarms and not ninja:
            target = min(alarms, key=lambda c: dist[spot][c])
        elif goals:
            target = max(sorted(goals), key=score)
        else:
            target = min((c["id"] for c in mine if set(c["neighbors"]) & border), key=lambda c: dist[spot][c], default=spot)
        claimed[target] = claimed.get(target, 0) + 1
        orders.append({"type": "move", "army": a["id"], "to": target})

    front = sorted((c for c in mine if c["recruit_left"] >= 60 and not guard.get(c["id"])),
                   key=lambda c: min((dist[c["id"]][n] for n in border), default=0))
    ninjas = sum(s["soldiers"] for a in shadow for s in a["squads"])
    for c in front[:3]:
        stealth = ninjas * 5 < state["me"]["soldiers"]
        price = 14 if stealth else 14
        n = min(c["recruit_left"], gold // price)
        if n < 60 or len(shadow) + len(field) > 30:
            break
        squads = [men(NINJA, n)] if stealth else [men(SPEAR, n * 0.65), men(BOW, n * 0.35)]
        orders.append({"type": "raise", "city": c["id"], "name": "忍組" if stealth else "地侍", "formation": "gyorin",
                       "squads": squads})
        ninjas += n if stealth else 0
        gold -= n * price
    return orders


def engage(state):
    ninja = all(s["unit"] == "ninja" for a in state["my_armies"] for s in a["squads"])
    answer = {}
    for rival, power in state["powers"].items():
        ratio = state["my_power"] / max(1, power)
        answer[rival] = "attack" if ratio >= (1.4 if ninja else 1.0) else "hold" if state["defending"] and ratio > 0.7 else "avoid"
    return answer


def battle(state):
    if state["round"] > 3 and state["my_power"] < 0.4 * state["enemy_power"]:
        return {"all": "retreat"}
    rear = [e for e in state["enemy_squads"] if e["row"] == "rear"]
    if not rear:
        return {}
    best = max(rear, key=lambda e: e["power"])["id"]
    return {s["id"]: {"do": "flank", "target": best} for s in state["my_squads"] if s["unit"] == "ninja"}
