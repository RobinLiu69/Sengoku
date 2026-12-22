"""戰國 AI 兵法 — 玩家範例。複製這個檔案、改成自己的戰術，交出這一個 .py 檔即可。

四個函式：
    build(info)     開局編成部隊（必要）
    command(state)  每天下達行軍、徵募等指令（必要）
    engage(state)   與敵軍同城時，決定要不要開戰（可省略）
    battle(state)   會戰中每回合指揮各小隊（可省略）

自我檢查：在本檔所在資料夾執行 `python my_strategy.py`（需要同資料夾的 sample_input.json）。
"""

NAME = "範例家"          # 大名（顯示名稱，最多 16 字）
AUTHOR = "玩家名稱"      # 玩家名稱

# 全域變數在同一場比賽中會一直保留，可以用來記憶資訊
memory = {"max_soldiers": {}}


# ------------------------------------------------------------------ 1. 編成
def build(info):
    """6000 金：一支主力決戰、一支騎馬隊搶城、一支工兵隊拆城。"""
    return {"armies": [
        {"name": "本隊", "formation": "gyorin", "squads": [
            {"unit": "samurai", "weapon": "naginata", "armor": "domaru", "gear": "nobori",
             "soldiers": 70, "row": "front"},
            {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "none",
             "soldiers": 100, "row": "front"},
            {"unit": "archer", "weapon": "yumi", "armor": "haraate", "gear": "none",
             "soldiers": 100, "row": "rear"},
        ]},
        {"name": "騎馬隊", "formation": "hoshi", "squads": [
            {"unit": "cavalry", "weapon": "bajo_yari", "armor": "domaru", "gear": "none",
             "soldiers": 50, "row": "front"},
        ]},
        {"name": "工兵隊", "formation": "choda", "squads": [
            {"unit": "engineer", "weapon": "yari", "armor": "haraate", "gear": "hyoro",
             "soldiers": 100, "row": "front"},
        ]},
    ]}


# ------------------------------------------------------------------ 2. 每日指令
def command(state):
    orders = []
    cities, distance = state["cities"], state["distance"]
    home = state["me"]["capital"]
    gold = state["me"]["gold"]
    claimed = set()                       # 避免兩支部隊搶同一座城

    # 敵軍逼近本城（路程 7 以內）時，全軍回防
    threat = sum(a["power"] for a in state["enemy_armies"] if distance[where(a)][home] <= 7)

    for army in state["my_armies"]:
        if army["retreating"]:            # 敗退中無法指揮
            continue
        here = army["city"]

        # 停在自己的城裡就先補員
        if here and cities[here]["owner"] == "me":
            room = cities[here]["recruit_left"]
            for squad in army["squads"]:
                need = min(100 - squad["soldiers"], room, int(gold // 25))
                if need >= 10:
                    orders.append({"type": "reinforce", "squad": squad["id"], "soldiers": need})
                    gold -= need * 25     # 粗估單價，避免超支
                    room -= need

        if threat > 0:
            target = home
        elif army["food"] <= 3:           # 快斷糧：回最近的我方城池
            mine = [c for c in cities if cities[c]["owner"] == "me"]
            target = min(mine, key=lambda c: distance[where(army)][c]) if mine else home
        elif here and cities[here]["owner"] != "me":
            target = here                 # 正在攻城，留下來打完
        else:
            target = pick_target(state, army, claimed)
        claimed.add(target)
        orders.append({"type": "move", "army": army["id"], "to": target})

    # 錢夠多就在本城組建新部隊
    if gold >= 1200 and len(state["my_armies"]) < 5 and cities[home]["recruit_left"] >= 100:
        orders.append({"type": "raise", "city": home, "name": "援軍", "formation": "gyorin", "squads": [
            {"unit": "ashigaru", "weapon": "yari", "armor": "domaru", "gear": "nobori",
             "soldiers": 100, "row": "front"}]})
    return orders


def where(army):
    """部隊所在城池；在道路上時回傳前方的城池。"""
    return army["city"] or army["road"]["to"]


def pick_target(state, army, claimed):
    """挑選最近、且守軍打得贏的非我方城池。"""
    cities, distance = state["cities"], state["distance"]

    def guard_power(city_id):
        return sum(a["power"] for a in state["enemy_armies"] if where(a) == city_id)

    options = [c for c in cities.values()
               if c["owner"] != "me" and c["id"] not in claimed and guard_power(c["id"]) < army["power"]]
    if not options:
        return where(army)
    return min(options, key=lambda c: distance[where(army)][c["id"]] + c["defense"] / 30)["id"]


# ------------------------------------------------------------------ 3. 遭遇：要不要開戰？
def engage(state):
    ratio = state["my_power"] / max(1, state["enemy_power"])
    if state["city"]["is_capital"]:
        return "attack"                   # 本城決戰，沒有退路
    if ratio >= 0.9:
        return "attack"
    return "hold" if ratio >= 0.6 else "avoid"


# ------------------------------------------------------------------ 4. 會戰指揮
def battle(state):
    orders = {}
    # 戰力只剩敵軍 35% 以下：全軍撤退保留兵力
    if state["round"] >= 3 and state["my_power"] < state["enemy_power"] * 0.35:
        return {"all": {"do": "retreat"}}

    aimed = {}                                             # 每個目標已被幾支小隊鎖定
    enemies = {e["id"]: e for e in state["enemy_squads"]}
    for squad in state["my_squads"]:
        if squad["mounted"] and not squad["charged"]:
            soft = [e for e in enemies.values() if e["weapon_class"] != "polearm" and e["row"] == "front"]
            if soft:                                       # 騎馬隊只突擊非長柄的前排
                weakest = min(soft, key=lambda e: e["soldiers"])
                orders[squad["id"]] = {"do": "charge", "target": weakest["id"]}
        elif squad["targets"] and not squad["mounted"]:
            # 分散火力：集火第 2 支只剩 80%、第 3 支起 60%
            def worth(target):
                return squad["targets"][target] * (1.0, 0.8, 0.6)[min(2, aimed.get(target, 0))]
            best = max(squad["targets"], key=worth)
            aimed[best] = aimed.get(best, 0) + 1
            # 近戰兵的第一次突擊傷害較高，但別撞上長柄
            charge = not squad["ranged"] and not squad["charged"] and enemies[best]["weapon_class"] != "polearm"
            orders[squad["id"]] = {"do": "charge" if charge else "attack", "target": best}
    return orders                                          # 沒下令的小隊會使用預設戰術


# ------------------------------------------------------------------ 自我檢查（比賽時不會執行）
if __name__ == "__main__":
    import json
    with open("sample_input.json", encoding="utf-8") as file:
        sample = json.load(file)
    for function in (build, command, engage, battle):
        print(f"{function.__name__}() ->")
        print(json.dumps(function(sample[function.__name__]), ensure_ascii=False, indent=2))
