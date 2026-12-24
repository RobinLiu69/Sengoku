"""戰國 AI 兵法 — 玩家範例。複製這個檔案、改成自己的策略，交出這一個 .py 檔即可。

四個函式：
    build(info)     開局：選家風、排研究順序、編成部隊（必要）
    command(state)  每天下達行軍、徵兵、建築、研究等指令（必要）
    engage(state)   與他國部隊相遇時，決定要不要開戰（可省略）
    battle(state)   會戰中每回合指揮各小隊（可省略）

這份範例只示範各種指令怎麼寫，不是推薦的打法。

自我檢查：在本檔所在資料夾執行 `python my_strategy.py`（需要同資料夾的 sample_input.json）。
"""

NAME = "範例家"          # 大名（顯示名稱，最多 16 字）
AUTHOR = "玩家名稱"      # 玩家名稱

# 常用裝備。每人費用 = 兵種 + 武器 + 鎧甲 + 配件
SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "nobori", "row": "front"}     # 11 金
BOW = {"unit": "archer", "weapon": "yumi", "armor": "none", "gear": "none", "row": "rear"}              # 11 金
LADDER = {"unit": "ashigaru", "weapon": "yari", "armor": "haraate", "gear": "hashigo", "row": "front"}  # 11 金，攻城快
SCOUT = {"unit": "hayauma", "weapon": "bajo_yari", "row": "reserve"}                                    # 早馬：30 騎就能看清鄰城的敵軍

DOCTRINE = "agrarian"    # 家風：農政（糧多兵多）
RESEARCH = ["irrigation", "rakuichi", "drill", "spear_wall", "kenchi", "retainers", "heino", "masonry", "siegecraft"]
BUILDINGS = ["paddy", "market", "school", "barracks"]       # 每座城依序蓋這些

SAVE_UP = 3000           # 存到這麼多錢才組建新軍
ATTACK_RATIO = 0.9       # 我方戰力 ÷ 敵方戰力達到多少才主動開戰
RULES = {}               # 開局時記下規則數值，之後每天都能用
SEEN = {}                # 每支敵軍最後的行蹤 {部隊 id: (日子, 所在城, 戰力)}，走進城裡看不見之後還用得到


def men(kit, soldiers):
    """某套裝備配上人數，就是一支小隊。"""
    return dict(kit, soldiers=int(soldiers))


# ------------------------------------------------------------------ 1. 開局編成
def build(info):
    """一支主力負責會戰，兩支輕裝先遣隊分頭收中立城。"""
    RULES.update(info["rules"])
    return {
        "doctrine": DOCTRINE,
        "research": RESEARCH,
        "armies": [
            {"name": "本隊", "formation": "gyorin", "leader": "fierce", "squads": [men(SPEAR, 200), men(BOW, 120), men(SCOUT, 30)]},
            {"name": "先遣一", "formation": "gyorin", "squads": [men(LADDER, 150)]},
            {"name": "先遣二", "formation": "gyorin", "squads": [men(LADDER, 150)]},
        ],
    }


# ------------------------------------------------------------------ 2. 每日指令
def where(army):
    """部隊所在城池；在道路或海上時回傳前方的城池。"""
    return army["city"] or army["road"]["to"]


def fill_blanks(cities):
    """還沒打聽到的欄位是 None，直接拿來計算會出錯；這裡先填上隨便估的數字。"""
    guess = {"owner": "neutral", "defense": 150, "max_defense": 150, "income": 50, "farm": 30, "loyalty": 60, "recruit_left": 0, "buildings": []}
    for city in cities.values():
        for key, value in guess.items():
            if city[key] is None:
                city[key] = value


def scouting(state, border, gold):
    """情報：在最近的強敵居城安插細作，再探查一座不知虛實的邊境城。"""
    me, cities, orders = state["me"], state["cities"], []
    seats = [nation["home"] for nation in state["factions"].values() if nation["alive"] and nation["home"]]     # 沒探到居城在哪裡是 None
    seats = [c for c in seats if cities[c]["owner"] not in ("me", "neutral")]
    stale = [c for c in border if cities[c]["garrison"] is None and c not in seats]        # None 是不知道有沒有守軍
    near = state["distance"][me["home"]].get
    plans = [(c, "stay", 80) for c in sorted(seats, key=near)[:1]] + [(c, "scout", 40) for c in sorted(stale, key=near)[:1]]
    for city, act, cost in plans:
        if city not in me["spies"] and len(me["spies"]) + len(orders) < me["max_spies"] and gold > 800:
            orders.append({"type": "spy", "city": city, "act": act})
            gold -= cost
    return orders, gold


def manage(state, calm, gold):
    """內政：米不夠就買、錢有餘就蓋建築。回傳（指令, 剩下的錢）。"""
    orders, me, cities = [], state["me"], state["cities"]
    shortage = me["ration"] * 10 - me["rice"]               # 存米要夠全軍吃 10 天
    if shortage > 0 and gold > 500:
        amount = int(min(shortage, gold / 3, 1500))
        orders.append({"type": "trade", "rice": amount})
        gold -= amount * 1.3
    for cid in calm:
        city = cities[cid]
        if city["project"] or len(city["buildings"]) >= city["slots"]:
            continue                                        # 正在蓋，或建築格滿了
        for building in BUILDINGS:
            if building not in city["buildings"]:
                if gold > 1500:
                    orders.append({"type": "build", "city": cid, "building": building})
                    gold -= 700
                break
    return orders, gold


def command(state):
    cities, distance, me = state["cities"], state["distance"], state["me"]
    fill_blanks(cities)
    mine = [c for c in cities if cities[c]["owner"] == "me"]

    # 每座城裡（或正往那裡走）的他國戰力；detail 是 1 的只是遠望的估計
    guard = {}
    for army in state["enemy_armies"]:
        guard[where(army)] = guard.get(where(army), 0) + army["power"]
    # 城牆後的守軍要派斥候或細作才看得到。看不到的城，就當作十天內走進去的敵軍都還在裡面
    SEEN.update({army["id"]: (state["day"], where(army), army["power"]) for army in state["enemy_armies"]})
    for last, city, power in SEEN.values():
        if state["day"] - 10 <= last < state["day"] and cities[city]["garrison"] is None and cities[city]["owner"] != "me":
            guard[city] = guard.get(city, 0) + power
    calm = [c for c in mine if not guard.get(c)]            # 沒有敵軍的城才能徵兵與建造
    recruits = {c: cities[c]["recruit_left"] for c in calm}

    orders, gold = manage(state, calm, me["gold"])

    # 與我方接壤的非我方城池，就是可以進攻的目標
    border = {n for c in mine for n in cities[c]["neighbors"] if cities[n]["owner"] != "me"}
    spies, gold = scouting(state, border, gold)
    orders += spies
    claimed = {}                                    # 每個目標已經派了幾支部隊
    # 補員的軍令還在路上的部隊，先不要重複下令
    waiting = {c["order"]["squad"] for c in me["couriers"] if c["order"]["type"] == "reinforce"}

    # 領地的農產養得起多少兵（農產欄位是全年平均）
    room = sum(cities[c]["farm"] for c in mine) / RULES.get("ration", 0.1) - me["soldiers"]

    for army in state["my_armies"]:
        if army["retreating"]:                      # 敗退中無法指揮
            continue
        here, spot, power = army["city"], where(army), army["power"]
        at_home = here in mine

        # 停在自己的城裡就先補員
        if here in calm and gold >= 500:
            for squad in army["squads"]:
                amount = int(min(recruits[here], room, gold / 2 / squad["price"]))
                if amount >= 10 and squad["id"] not in waiting:
                    orders.append({"type": "reinforce", "squad": squad["id"], "soldiers": amount})
                    gold -= amount * squad["price"]
                    recruits[here] -= amount
                    room -= amount

        def value(city):
            """目標的吸引力：收入高、距離近、城防低、還沒有人去。"""
            days = distance[spot][city] / army["speed"] + cities[city]["defense"] / max(1, army["siege"])
            return cities[city]["income"] / (2 + days) / (1 + claimed.get(city, 0))

        invaded = [c for c in mine if 0 < guard.get(c, 0) < power and distance[spot][c] <= 10]
        targets = [c for c in border if guard.get(c, 0) < power]
        nearest = min(mine, key=lambda c: distance[spot][c]) if mine else spot
        if not at_home and army["food"] <= distance[spot][nearest] / army["speed"] + 2:
            goal = nearest                                              # 剩下的兵糧只夠走回去
        elif here and not at_home and guard.get(here, 0) < power:
            goal = here                                                 # 正在攻城，留下來打完
        elif invaded:
            goal = min(invaded, key=lambda c: distance[spot][c])        # 附近的城被打，趕去救
        elif targets:
            goal = max(sorted(targets), key=value)
        else:
            goal = spot
        claimed[goal] = claimed.get(goal, 0) + 1
        orders.append({"type": "move", "army": army["id"], "to": goal})

    # 錢存夠了，就在最靠近前線的城組建新軍
    if gold >= SAVE_UP and room >= 100:
        camps = [c for c in calm if recruits[c] >= 100]
        if camps:
            camp = min(camps, key=lambda c: min((distance[c][b] for b in border), default=0))
            size = min(recruits[camp], gold // 11, room)
            orders.append({"type": "raise", "city": camp, "name": "援軍", "formation": "gyorin",
                           "squads": [men(SPEAR, size * 0.6), men(BOW, size * 0.4)]})
    return orders


# ------------------------------------------------------------------ 3. 遭遇：要不要開戰？
def engage(state):
    """對在場的每個國家分別表態。"""
    answer = {}
    for rival, power in state["powers"].items():
        ratio = state["my_power"] / max(1, power)
        if ratio >= ATTACK_RATIO:
            answer[rival] = "attack"
        elif state["defending"] or ratio >= 0.6:
            answer[rival] = "hold"
        else:
            answer[rival] = "avoid"
    return answer


# ------------------------------------------------------------------ 4. 會戰指揮
def battle(state):
    """示範三種寫法：全軍同一個命令、指定某幾支小隊、其餘交給預設戰術。"""
    if state["round"] >= 2 and state["my_power"] < state["enemy_power"] * 0.4:
        return {"all": "retreat"}                                   # 全軍撤退
    orders = {}
    if state["round"] == 1:                                         # 第 1 回合近戰還打不到人，前排先堅守
        for squad in state["my_squads"]:
            if squad["row"] == "front":
                orders[squad["id"]] = "guard"
    return orders


# ------------------------------------------------------------------ 自我檢查（比賽時不會執行）
if __name__ == "__main__":
    import json
    with open("sample_input.json", encoding="utf-8") as file:
        sample = json.load(file)
    for function in (build, command, engage, battle):
        print(f"{function.__name__}() ->")
        print(json.dumps(function(sample[function.__name__]), ensure_ascii=False, indent=2))
