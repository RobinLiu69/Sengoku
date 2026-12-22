"""陪練：鐵砲與長槍的混成主力，雨天不求戰；另派小隊收城。"""
NAME = "天下布武"
AUTHOR = "陪練"


def squad(unit, weapon, armor, gear, soldiers, row):
    return {"unit": unit, "weapon": weapon, "armor": armor, "gear": gear, "soldiers": soldiers, "row": row}


def build(info):
    return {"armies": [
        {"name": "天下布武", "formation": "ganko", "squads": [
            squad("ashigaru", "yari", "domaru", "jindaiko", 100, "front"),
            squad("ashigaru", "yari", "domaru", "nobori", 100, "front"),
            squad("gunner", "tanegashima", "none", "kappa", 75, "rear"),
            squad("archer", "yumi", "none", "none", 60, "rear"),
        ]},
        {"name": "先遣", "formation": "choda", "squads": [
            squad("ashigaru", "yari", "haraate", "nobori", 100, "front")]},
        {"name": "別働", "formation": "choda", "squads": [
            squad("ashigaru", "yari", "haraate", "hashigo", 65, "front")]},
    ]}


def where(army):
    return army["city"] or army["road"]["to"]


def command(state):
    cities, dist = state["cities"], state["distance"]
    home, goal = state["me"]["capital"], state["enemy"]["capital"]
    gold, orders, taken = state["me"]["gold"], [], set()
    foes = state["enemy_armies"]

    def guard(cid):
        return sum(a["power"] for a in foes if where(a) == cid)

    ranked = sorted(state["my_armies"], key=lambda a: -a["power"])
    invaders = [a for a in foes if dist[where(a)][home] <= 6]
    for index, army in enumerate(ranked):
        if army["retreating"]:
            continue
        here, spot = army["city"], where(army)
        if here and cities[here]["owner"] == "me":
            left = cities[here]["recruit_left"]
            for s in army["squads"]:
                need = min(100 - s["soldiers"], left, gold // 18)
                if need >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": need})
                    gold, left = gold - need * 18, left - need
        if invaders:
            target = home
        elif here and cities[here]["owner"] != "me" and not guard(here):
            target = here
        elif army["food"] <= 3:
            target = min((c for c in cities if cities[c]["owner"] == "me"), key=lambda c: dist[spot][c], default=home)
        else:
            options = [c for c in cities if cities[c]["owner"] != "me" and c not in taken
                       and guard(c) < army["power"] * 0.95]
            if index == 0 and state["day"] > 20 and army["power"] > 280:
                target = goal
            elif options:
                target = min(options, key=lambda c: (dist[spot][c], -cities[c]["income"]))
            else:
                target = home
        taken.add(target)
        orders.append({"type": "move", "army": army["id"], "to": target})
        if here and cities[here]["owner"] != "me":
            orders.append({"type": "formation", "army": army["id"],
                           "formation": "ganko" if index == 0 else "gyorin"})
    if len(state["my_armies"]) < 5 and gold >= 1300:
        orders.append({"type": "raise", "city": home, "name": "後詰", "formation": "gyorin", "squads": [
            squad("ashigaru", "yari", "domaru", "nobori", 100, "front")]})
    return orders


def engage(state):
    ratio = state["my_power"] / max(1, state["enemy_power"])
    if state["weather"] == "rain" and not state["defending"]:
        return "attack" if ratio > 1.5 else "hold"
    return "attack" if ratio > 0.95 else "hold" if ratio > 0.6 else "avoid"


def battle(state):
    if state["round"] > 3 and state["my_power"] < 0.35 * state["enemy_power"]:
        return {"all": "retreat"}
    riders = any(e["mounted"] for e in state["enemy_squads"])
    orders = {}
    for s in state["my_squads"]:
        if s["weapon_class"] == "polearm" and s["row"] == "front":
            if state["round"] == 1 or (riders and state["round"] <= 3):
                orders[s["id"]] = "guard"
        elif s["targets"]:
            orders[s["id"]] = {"do": "attack", "target": max(s["targets"], key=s["targets"].get)}
    return orders
