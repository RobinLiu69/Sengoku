"""陪練：籠城經營。先收下本城周邊，主力扼守要衝，兵力佔優後才推進。"""
NAME = "金城湯池"
AUTHOR = "陪練"


def squad(unit, weapon, armor, gear, soldiers, row):
    return {"unit": unit, "weapon": weapon, "armor": armor, "gear": gear, "soldiers": soldiers, "row": row}


def build(info):
    return {"armies": [
        {"name": "本陣", "formation": "hoen", "squads": [
            squad("samurai", "nagae_yari", "domaru", "jindaiko", 70, "front"),
            squad("ashigaru", "yari", "domaru", "none", 100, "front"),
            squad("archer", "daikyu", "none", "none", 100, "rear")]},
        {"name": "北組", "formation": "gyorin", "squads": [
            squad("ashigaru", "yari", "haraate", "hashigo", 90, "front")]},
        {"name": "南組", "formation": "gyorin", "squads": [
            squad("ashigaru", "yari", "haraate", "hashigo", 90, "front")]},
    ]}


def where(army):
    return army["city"] or army["road"]["to"]


def command(state):
    cities, dist = state["cities"], state["distance"]
    home, goal = state["me"]["capital"], state["enemy"]["capital"]
    gold, orders, taken = state["me"]["gold"], [], set()
    foes = state["enemy_armies"]
    half = dist[home][goal] / 2
    mine_power = sum(a["power"] for a in state["my_armies"])
    push = state["day"] > 28 and mine_power > 1.2 * sum(a["power"] for a in foes)

    def guard(cid):
        return sum(a["power"] for a in foes if where(a) == cid)

    for army in sorted(state["my_armies"], key=lambda a: -a["power"]):
        if army["retreating"]:
            continue
        here, spot = army["city"], where(army)
        if here and cities[here]["owner"] == "me":
            left = cities[here]["recruit_left"]
            for s in army["squads"]:
                need = min(100 - s["soldiers"], left, gold // 20)
                if need >= 10:
                    orders.append({"type": "reinforce", "squad": s["id"], "soldiers": need})
                    gold, left = gold - need * 20, left - need
        # 保護被圍攻或即將被圍攻的城
        alarms = [a for a in foes if cities[where(a)]["owner"] == "me" and a["power"] < army["power"] * 1.3]
        if alarms:
            target = where(min(alarms, key=lambda a: dist[spot][where(a)]))
        elif here and cities[here]["owner"] != "me" and not guard(here):
            target = here
        else:
            reach = 99 if push else half
            options = [c for c in cities if cities[c]["owner"] != "me" and c not in taken
                       and dist[home][c] <= reach and guard(c) < army["power"]]
            target = min(options, key=lambda c: (dist[spot][c], -cities[c]["income"])) if options else \
                max((c for c in cities if cities[c]["owner"] == "me" and dist[home][c] < half),
                    key=lambda c: cities[c]["max_defense"] * (c != home), default=home)
        taken.add(target)
        orders.append({"type": "move", "army": army["id"], "to": target})
    if len(state["my_armies"]) < 5 and gold >= 1500:
        orders.append({"type": "raise", "city": home, "name": "番眾", "formation": "gyorin", "squads": [
            squad("ashigaru", "yari", "domaru", "nobori", 60, "front"),
            squad("archer", "yumi", "none", "none", 60, "rear")]})
    return orders


def engage(state):
    ratio = state["my_power"] / max(1, state["enemy_power"])
    if state["defending"]:
        return "attack" if ratio > 1.1 else "hold"
    return "attack" if ratio > 1 else "hold" if ratio > 0.7 else "avoid"


def battle(state):
    if not state["defending"] and state["round"] > 3 and state["my_power"] < 0.4 * state["enemy_power"]:
        return {"all": "retreat"}
    return {}
