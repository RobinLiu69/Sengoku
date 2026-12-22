"""戰國 AI 兵法 — 玩家範例。複製這個檔案、改成自己的戰術，交出這一個 .py 檔即可。

四個函式：
    build(info)     開局編成部隊（必要）
    command(state)  每天下達行軍、徵兵等指令（必要）
    engage(state)   與他國部隊同城時，決定要不要開戰（可省略）
    battle(state)   會戰中每回合指揮各小隊（可省略）

這份範例寫得中規中矩，刻意留了幾個弱點；README「教學」一章示範怎麼看戰報把它們找出來。

自我檢查：在本檔所在資料夾執行 `python my_strategy.py`（需要同資料夾的 sample_input.json）。
"""

NAME = "範例家"          # 大名（顯示名稱，最多 16 字）
AUTHOR = "玩家名稱"      # 玩家名稱

# 常用裝備。每人費用 = 兵種 + 武器 + 鎧甲 + 配件
SPEAR = {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "nobori", "row": "front"}     # 11 金
BOW = {"unit": "archer", "weapon": "yumi", "armor": "none", "gear": "none", "row": "rear"}              # 11 金
LADDER = {"unit": "ashigaru", "weapon": "yari", "armor": "haraate", "gear": "hashigo", "row": "front"}  # 11 金，攻城快

SAVE_UP = 3000           # 存到這麼多錢才組建新軍
ATTACK_RATIO = 0.9       # 我方戰力 ÷ 敵方戰力達到多少才主動開戰


def men(kit, soldiers):
    """某套裝備配上人數，就是一支小隊。"""
    return dict(kit, soldiers=int(soldiers))


# ------------------------------------------------------------------ 1. 開局編成
def build(info):
    """一支主力負責會戰，兩支輕裝先遣隊分頭收中立城。"""
    return {"armies": [
        {"name": "本隊", "formation": "gyorin", "squads": [men(SPEAR, 240), men(BOW, 160)]},
        {"name": "先遣一", "formation": "gyorin", "squads": [men(LADDER, 150)]},
        {"name": "先遣二", "formation": "gyorin", "squads": [men(LADDER, 150)]},
    ]}


# ------------------------------------------------------------------ 2. 每日指令
def where(army):
    """部隊所在城池；在道路上時回傳前方的城池。"""
    return army["city"] or army["road"]["to"]


def command(state):
    orders = []
    cities, distance = state["cities"], state["distance"]
    gold = state["me"]["gold"]
    mine = [c for c in cities if cities[c]["owner"] == "me"]

    # 每座城裡（或正往那裡走）的他國戰力
    guard = {}
    for army in state["enemy_armies"]:
        guard[where(army)] = guard.get(where(army), 0) + army["power"]

    # 與我方接壤的非我方城池，就是可以進攻的目標
    border = {n for c in mine for n in cities[c]["neighbors"] if cities[n]["owner"] != "me"}
    claimed = {}                                    # 每個目標已經派了幾支部隊

    for army in state["my_armies"]:
        if army["retreating"]:                      # 敗退中無法指揮
            continue
        here, spot, power = army["city"], where(army), army["power"]
        at_home = here in mine

        # 停在自己的城裡就先補員（錢或徵兵上限不夠時，主程式會自動減少人數）
        if at_home and not guard.get(here) and gold >= 500:
            for squad in army["squads"]:
                amount = min(cities[here]["recruit_left"] // len(army["squads"]), int(gold / 2 / squad["price"]))
                if amount >= 10:
                    orders.append({"type": "reinforce", "squad": squad["id"], "soldiers": amount})
                    gold -= amount * squad["price"]

        def value(city):
            """目標的吸引力：收入高、距離近、城防低、還沒有人去。"""
            days = distance[spot][city] / army["speed"] + cities[city]["defense"] / max(1, army["siege"])
            return cities[city]["income"] / (2 + days) / (1 + claimed.get(city, 0))

        invaded = [c for c in mine if 0 < guard.get(c, 0) < power and distance[spot][c] <= 10]
        targets = [c for c in border if guard.get(c, 0) < power]
        if army["food"] <= 3 and not at_home and mine:
            goal = min(mine, key=lambda c: distance[spot][c])           # 快斷糧，回最近的我方城池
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
    if gold >= SAVE_UP and mine:
        camps = [c for c in mine if cities[c]["recruit_left"] >= 100 and not guard.get(c)]
        if camps:
            camp = min(camps, key=lambda c: min((distance[c][b] for b in border), default=0))
            size = min(cities[camp]["recruit_left"], gold // 11)
            orders.append({"type": "raise", "city": camp, "name": "援軍", "formation": "gyorin",
                           "squads": [men(SPEAR, size * 0.6), men(BOW, size * 0.4)]})
    return orders


# ------------------------------------------------------------------ 3. 遭遇：要不要開戰？
def engage(state):
    """對城內每個國家分別表態。"""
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
    """只在兩種情況插手，其餘交給預設戰術。"""
    # 第 3 回合起戰力不到敵方四成：全軍撤退保留兵力
    if state["round"] >= 3 and state["my_power"] < state["enemy_power"] * 0.4:
        return {"all": "retreat"}
    # 敵方有騎馬隊時，長柄兵前兩回合堅守，讓對方的突擊撞上槍陣
    orders = {}
    if state["round"] <= 2 and any(e["mounted"] for e in state["enemy_squads"]):
        for squad in state["my_squads"]:
            if squad["weapon_class"] == "polearm" and squad["row"] == "front":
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
