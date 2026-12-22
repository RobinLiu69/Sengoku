"""陪練：騎馬軍團。機動搶城，集中兵力獵殺落單敵軍，敵本城空虛時直取。"""
NAME = "風林火山"
AUTHOR = "陪練"

RIDER = {"unit": "cavalry", "weapon": "bajo_yari", "armor": "domaru", "gear": "nobori", "row": "front"}
SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "hashigo", "row": "front"}


def build(info):
    return {"armies": [
        {"name": "赤備", "formation": "hoshi", "squads": [dict(RIDER, soldiers=100), dict(RIDER, soldiers=36)]},
        {"name": "黑備", "formation": "hoshi", "squads": [dict(RIDER, soldiers=80)]},
        {"name": "足輕隊", "formation": "gyorin", "squads": [dict(SPEAR, soldiers=100)]},
    ]}


def where(army):
    return army["city"] or army["road"]["to"]


def command(state):
    cities, dist = state["cities"], state["distance"]
    home, goal = state["me"]["capital"], state["enemy"]["capital"]
    gold, orders, taken = state["me"]["gold"], [], set()
    foes = state["enemy_armies"]
    total = sum(a["power"] for a in state["my_armies"])
    danger = [a for a in foes if dist[where(a)][home] <= 6]
    for army in sorted(state["my_armies"], key=lambda a: -a["power"]):
        if army["retreating"]:
            continue
        here = army["city"]
        if here and cities[here]["owner"] == "me":
            left = cities[here]["recruit_left"]
            for s in army["squads"]:
                need = min(100 - s["soldiers"], left, gold // 23)
                if need >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": need})
                    gold, left = gold - need * 23, left - need
        spot = where(army)

        def guard(cid):
            return sum(a["power"] for a in foes if where(a) == cid)

        prey = [a for a in foes if a["power"] < army["power"] * 0.85 and dist[spot][where(a)] <= 7]
        if danger and dist[spot][home] <= 12:
            # 合兵打得贏就迎擊逼近的敵軍，否則守本城
            threat = min(danger, key=lambda a: a["power"])
            near = sum(a["power"] for a in state["my_armies"] if dist[where(a)][home] <= 12)
            target = where(threat) if near > threat["power"] else home
        elif here and cities[here]["owner"] != "me" and not guard(here):
            target = here
        elif prey:
            target = where(min(prey, key=lambda a: dist[spot][where(a)]))
        else:
            options = [c for c in cities if cities[c]["owner"] != "me" and guard(c) < army["power"] * 0.9
                       and (c not in taken or c == goal)
                       and (c != goal or (state["day"] > 25 and total > 250))]
            target = min(options, key=lambda c: dist[spot][c] - (6 if c == goal else 0)) if options else home
        taken.add(target)
        orders.append({"type": "move", "army": army["id"], "to": target})
    if len(state["my_armies"]) < 5 and gold >= 1100:
        squad = SPEAR if len(state["my_armies"]) % 2 else dict(RIDER, gear="none")
        price = 12 if squad is SPEAR else 21
        orders.append({"type": "raise", "city": home, "name": "增援", "formation": "gyorin",
                       "squads": [dict(squad, soldiers=min(100, gold // price))]})
    return orders


def engage(state):
    ratio = state["my_power"] / max(1, state["enemy_power"])
    foes = [s for a in state["enemy_armies"] for s in a["squads"]]
    spears = sum(s["soldiers"] for s in foes if s["weapon_class"] == "polearm" and not s["mounted"])
    need = 0.8 + 0.6 * spears / max(1, sum(s["soldiers"] for s in foes))
    if state["city"]["is_capital"] and state["defending"]:
        return "attack"
    return "attack" if ratio >= need else "avoid"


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
        elif state["round"] > 1 and not s["charged"]:
            # 對方全是長柄：等他們解除堅守後再突擊
            lazy = [e for e in state["enemy_squads"] if e["last_order"] != "guard" and e["row"] == "front"]
            if lazy:
                orders[s["id"]] = {"do": "charge", "target": min(lazy, key=lambda e: e["soldiers"])["id"]}
    return orders
