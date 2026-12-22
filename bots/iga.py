"""陪練：忍者游擊。多支隱密小隊避開主力、偷取空城，靠城池分數取勝。"""
NAME = "伊賀眾"
AUTHOR = "陪練"

NINJA = {"unit": "ninja", "weapon": "shuriken", "armor": "none", "gear": "kemuridama", "row": "front"}


def build(info):
    return {"armies": [{"name": f"忍組{n}", "formation": "kakuyoku", "squads": [dict(NINJA, soldiers=85)]}
                       for n in "甲乙丙丁"] + [
        {"name": "守備", "formation": "hoen", "squads": [
            {"unit": "ashigaru", "weapon": "yari", "armor": "haraate", "gear": "none", "soldiers": 100}]}]}


def where(army):
    return army["city"] or army["road"]["to"]


def command(state):
    cities, dist = state["cities"], state["distance"]
    home, goal = state["me"]["capital"], state["enemy"]["capital"]
    gold, orders, taken = state["me"]["gold"], [], set()
    foes = state["enemy_armies"]

    def guard(cid):
        return sum(a["power"] for a in foes if where(a) == cid)

    for army in state["my_armies"]:
        if army["retreating"]:
            continue
        here, spot = army["city"], where(army)
        if here and cities[here]["owner"] == "me":
            left = cities[here]["recruit_left"]
            for s in army["squads"]:
                need = min(100 - s["soldiers"], left, gold // 14)
                if need >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": need})
                    gold, left = gold - need * 14, left - need
        if army["name"] == "守備":
            continue
        if here and cities[here]["owner"] != "me" and not guard(here):
            target = here
        else:
            options = [c for c in cities if cities[c]["owner"] != "me" and c not in taken and not guard(c)
                       and (c != goal or state["day"] > 15)]
            target = min(options, key=lambda c: dist[spot][c] + cities[c]["defense"] / 20, default=home)
        if target != goal:
            taken.add(target)
        orders.append({"type": "move", "army": army["id"], "to": target})
    if len(state["my_armies"]) < 5 and gold >= 1100:
        orders.append({"type": "raise", "city": home, "name": "忍組", "formation": "kakuyoku",
                       "squads": [dict(NINJA, soldiers=min(100, gold // 14))]})
    return orders


def engage(state):
    if state["city"]["is_capital"] and state["defending"]:
        return "hold"
    return "attack" if state["my_power"] > 1.3 * state["enemy_power"] else "avoid"


def battle(state):
    if state["round"] > 1 and state["my_power"] < 0.7 * state["enemy_power"]:
        return {"all": "retreat"}
    return {}
