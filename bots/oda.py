"""陪練「鐵砲」：長槍在前、鐵砲在後的主力，雨天不求戰；專挑最弱的鄰國，一國一國吃掉。"""
NAME = "天下布武"
AUTHOR = "陪練"

SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "nobori", "row": "front"}
GUN = {"unit": "gunner", "weapon": "tanegashima", "armor": "none", "gear": "kappa", "row": "rear"}
LADDER = {"unit": "ashigaru", "weapon": "yari", "armor": "haraate", "gear": "hashigo", "row": "front"}


def men(spec, soldiers):
    return dict(spec, soldiers=int(soldiers))


def build(info):
    return {"armies": [
        {"name": "本隊", "formation": "ganko", "squads": [men(SPEAR, 260), men(GUN, 130)]},
        {"name": "先遣", "formation": "gyorin", "squads": [men(LADDER, 120)]},
        {"name": "別働", "formation": "gyorin", "squads": [men(LADDER, 120)]},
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
    # 鎖定最弱的接壤國家
    border = {n for c in mine for n in c["neighbors"] if cities[n]["owner"] != "me"}
    rivals = {cities[n]["owner"] for n in border} - {"neutral"}
    prey = min(rivals, key=lambda f: state["factions"][f]["cities"], default=None)

    # 同城的部隊合併成一支
    armies, stacked = [], {}
    for a in sorted(state["my_armies"], key=lambda a: -a["power"]):
        base = stacked.get(a["city"])
        if a["city"] and base and base["power"] + a["power"] < 400 + 0.35 * sum(x["power"] for x in state["my_armies"]):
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
        if own and gold > 400:
            for s in a["squads"]:
                n = min(cities[here]["recruit_left"] // len(a["squads"]), int(gold / s["price"]))
                if n >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": n})
                    gold -= n * s["price"]

        def score(c):
            days = dist[spot][c["id"]] / a["speed"] + c["defense"] / max(1, a["siege"])
            worth = c["income"] * (1.6 if c["owner"] == prey else 1.0)
            return worth / (2 + days) / (1 + claimed.get(c["id"], 0))
        alarms = [c for c in mine if 0 < guard.get(c["id"], 0) < a["power"] * 1.2 and dist[spot][c["id"]] <= 12]
        goals = [cities[n] for n in border if guard.get(n, 0) * 1.1 < a["power"]]
        if a["food"] <= 3 and not own:
            target = min((c["id"] for c in mine), key=lambda c: dist[spot][c], default=spot)
        elif here and not own and guard.get(here, 0) < a["power"]:
            target = here
        elif alarms:
            target = min(alarms, key=lambda c: dist[spot][c["id"]])["id"]
        elif goals:
            target = max(goals, key=score)["id"]
        else:
            target = min((c["id"] for c in mine if set(c["neighbors"]) & border), key=lambda c: dist[spot][c], default=spot)
        claimed[target] = claimed.get(target, 0) + 1
        orders.append({"type": "move", "army": a["id"], "to": target})

    # 其餘資金在最靠近前線的城池組建新軍
    front = sorted((c for c in mine if c["recruit_left"] >= 60 and not guard.get(c["id"])),
                   key=lambda c: min((dist[c["id"]][n] for n in border), default=0))
    for c in front[:3]:
        n = min(c["recruit_left"], gold // 14)
        if n < 60 or len(armies) > 30:
            break
        orders.append({"type": "raise", "city": c["id"], "name": "後詰", "formation": "ganko",
                       "squads": [men(SPEAR, n * 0.65), men(GUN, n * 0.35)]})
        gold -= n * 14
    return orders


def engage(state):
    answer = {}
    for rival, power in state["powers"].items():
        ratio = state["my_power"] / max(1, power)
        if state["weather"] == "rain" and not state["defending"]:
            ratio *= 0.7
        answer[rival] = "attack" if ratio > 0.95 else "hold" if ratio > 0.6 or state["defending"] else "avoid"
    return answer


def battle(state):
    if state["round"] > 3 and state["my_power"] < 0.35 * state["enemy_power"]:
        return {"all": "retreat"}
    riders = any(e["mounted"] for e in state["enemy_squads"])
    return {s["id"]: "guard" for s in state["my_squads"]
            if s["weapon_class"] == "polearm" and s["row"] == "front"
            and (state["round"] == 1 or (riders and state["round"] <= 3))}
