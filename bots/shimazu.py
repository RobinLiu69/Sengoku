"""陪練「精兵」：武士與大弓組成一支決戰主力，直取最近敵國的居城；小隊跟在後面收城。"""
NAME = "丸十字"
AUTHOR = "陪練"

SAMURAI = {"unit": "samurai", "weapon": "naginata", "armor": "tosei", "gear": "none", "row": "front"}
BOW = {"unit": "archer", "weapon": "daikyu", "armor": "none", "gear": "hiya", "row": "rear"}
LEVY = {"unit": "ashigaru", "weapon": "yari", "armor": "haraate", "gear": "hashigo", "row": "front"}


def men(spec, soldiers):
    return dict(spec, soldiers=int(soldiers))


def build(info):
    return {"armies": [
        {"name": "本隊", "formation": "gyorin", "squads": [men(SAMURAI, 170), men(BOW, 130)]},
        {"name": "先手", "formation": "gyorin", "squads": [men(LEVY, 150)]},
        {"name": "後備", "formation": "gyorin", "squads": [men(LEVY, 150)]},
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
    if not state["my_armies"]:
        return [{"type": "raise", "city": c["id"], "name": "再起", "squads": [men(LEVY, 60)]} for c in mine[:1]]

    armies = sorted(state["my_armies"], key=lambda a: -a["power"])
    main = armies[0]
    for a in armies[1:]:
        if a["city"] and a["city"] == main["city"] and (len(armies) > 12 or a["squads"][0]["unit"] == "samurai"):
            orders.append({"type": "merge", "army": a["id"], "to": main["id"]})
            a["merged"] = True
    claimed = {}
    for a in armies:
        if a["retreating"] or a.get("merged"):
            continue
        here, spot = a["city"], where(a)
        own = here and cities[here]["owner"] == "me"
        if own and gold > 400 and (a is main or gold > 3000):
            for s in a["squads"]:
                n = min(cities[here]["recruit_left"] // len(a["squads"]), int(gold / s["price"]))
                if n >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": n})
                    gold -= n * s["price"]

        def score(cid):
            c = cities[cid]
            days = dist[spot][cid] / a["speed"] + c["defense"] / max(1, a["siege"])
            prize = 2.0 if a is main and c["owner"] != "neutral" else 1.0
            return prize * c["income"] / (2 + days) / (1 + claimed.get(cid, 0))
        alarms = [c["id"] for c in mine if 0 < guard.get(c["id"], 0) < a["power"] * 1.1 and dist[spot][c["id"]] <= 14]
        goals = [n for n in border if guard.get(n, 0) < a["power"]]
        if a["food"] <= 3 and not own:
            target = min((c["id"] for c in mine), key=lambda c: dist[spot][c], default=spot)
        elif here and not own and guard.get(here, 0) < a["power"]:
            target = here
        elif alarms:
            target = min(alarms, key=lambda c: dist[spot][c])
        elif goals:
            target = max(sorted(goals), key=score)
        else:
            target = where(main) if a is not main else min((c["id"] for c in mine), key=lambda c: dist[spot][c], default=spot)
        claimed[target] = claimed.get(target, 0) + 1
        orders.append({"type": "move", "army": a["id"], "to": target})

    front = sorted((c for c in mine if c["recruit_left"] >= 60 and not guard.get(c["id"])),
                   key=lambda c: min((dist[c["id"]][n] for n in border), default=0))
    for c in front[:4]:
        elite = state["day"] % 2 == 0
        price = 21 if elite else 12
        n = min(c["recruit_left"], gold // price)
        if n < 50 or len(armies) > 30:
            break
        squads = [men(SAMURAI, n * 0.55), men(BOW, n * 0.45)] if elite else [men(LEVY, n)]
        orders.append({"type": "raise", "city": c["id"], "name": "馬廻" if elite else "地頭", "formation": "gyorin",
                       "squads": squads})
        gold -= n * price
    return orders


def engage(state):
    return {rival: "attack" if state["my_power"] > 0.9 * power else "hold" if state["defending"] else "avoid"
            for rival, power in state["powers"].items()}


def battle(state):
    if state["round"] > 4 and state["my_power"] < 0.3 * state["enemy_power"]:
        return {"all": "retreat"}
    return {}
